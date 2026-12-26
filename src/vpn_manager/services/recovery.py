import re
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.linux import systemd

TIMEOUT_SECONDS = 180
BOOT_ID_FILE = Path("/proc/sys/kernel/random/boot_id")
ID_PATTERN = re.compile(r"[0-9a-f]{32}")
EMERGENCY_WARNING = "Emergency recovery may restore the original public IP."


@dataclass(frozen=True)
class Transaction:
    transaction_id: str
    boot_id: str
    deadline_ns: int
    changes: dict[str, Any]

    @property
    def marker_before(self) -> bool:
        return self.changes["test_marker"]["before"]


def _journal() -> Path:
    return config.STATE_DIR / "recovery.json"


def _lock() -> Path:
    return config.STATE_DIR / "recovery.lock"


def _marker() -> Path:
    return config.STATE_DIR / "recovery-test.marker"


@contextmanager
def preview_guard() -> Iterator[bool]:
    """Read recovery state without opening a writable lock or creating a file."""
    with config.change_lock(_lock(), shared=True, create=False):
        yield _present(_journal()) or _present(_marker())


def _present(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _boot_id() -> str:
    return uuid.UUID(BOOT_ID_FILE.read_text(encoding="ascii").strip()).hex


def _valid_id(value: object) -> bool:
    return isinstance(value, str) and ID_PATTERN.fullmatch(value) is not None


def _read_pending() -> Transaction | None:
    journal = _journal()
    if not journal.exists():
        return None
    record = config.read_json(journal)
    try:
        transaction = Transaction(**record)
        changes = transaction.changes
        if (
            not _valid_id(transaction.transaction_id)
            or not _valid_id(transaction.boot_id)
            or type(transaction.deadline_ns) is not int
            or transaction.deadline_ns <= 0
        ):
            raise ValueError
        if set(changes) == {"main"} and changes["main"] is True:
            return transaction
        if set(changes) == {"main_update"}:
            from vpn_manager.services import main_vpn

            main_vpn.validate_snapshot(changes["main_update"])
            return transaction
        if set(changes) == {"direct"}:
            from vpn_manager.services import exclusions

            exclusions.validate_snapshot(changes["direct"])
            return transaction
        if set(changes) == {"public_admin"}:
            from vpn_manager.services import public_admin

            public_admin.validate_snapshot(changes["public_admin"])
            return transaction
        marker = changes["test_marker"]
        before = marker["before"]
        if (
            type(before) is not bool
            or marker["after"] is not (not before)
            or set(changes) != {"test_marker"}
            or set(marker) != {"before", "after"}
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError, VpnError):
        raise VpnError("Invalid recovery journal. Check storage from the local console.") from None
    return transaction


@contextmanager
def observation() -> Iterator[None]:
    """Keep the final status check and optional unbound probe atomic against recovery."""
    with config.change_lock(_lock(), shared=True):
        pending = _read_pending()
        # Leave enough time for the bounded probe and guard verification.
        if pending and (
            pending.boot_id != _boot_id()
            or pending.deadline_ns - time.monotonic_ns() < 30_000_000_000
        ):
            raise BusyError("Recovery deadline near. Retry the status check.")
        yield


def _remove(path: Path) -> None:
    path.unlink(missing_ok=True)
    config.sync_directory(path.parent)


def _set_marker(present: bool) -> None:
    if present:
        config.write_file(_marker(), "VPN Manager recovery test\n")
    else:
        _remove(_marker())


def _restore(transaction: Transaction) -> None:
    if "direct" in transaction.changes:
        from vpn_manager.services.exclusions import restore

        restore(transaction.changes["direct"])
    elif "public_admin" in transaction.changes:
        from vpn_manager.services.public_admin import restore

        restore(transaction.changes["public_admin"])
    elif "main" in transaction.changes:
        from vpn_manager.services.main_vpn import restore

        restore(transaction.transaction_id)
    elif "main_update" in transaction.changes:
        from vpn_manager.services.main_vpn import restore_update

        restore_update(transaction.changes["main_update"], reboot=transaction.boot_id != _boot_id())
    else:
        _set_marker(transaction.marker_before)
    _remove(_journal())


def start_test(*, dry_run: bool) -> dict[str, Any]:
    with config.change_lock(_lock()):
        if _read_pending() is not None:
            raise BusyError("Recovery already pending. Resolve it before starting another test.")
        before = _marker().exists()
        changes = {"test_marker": {"before": before, "after": not before}}
        result = {"changes": changes, "timeout_seconds": TIMEOUT_SECONDS}
        if dry_run:
            return {**result, "transaction_state": "preview"}
        transaction = _begin(changes)
        # The durable journal and independent timer can restore after interruption.
        _set_marker(not before)
        return {**result, **_pending_report(transaction)}


def _begin(changes: dict[str, Any]) -> Transaction:
    deadline_ns = time.monotonic_ns() + TIMEOUT_SECONDS * 1_000_000_000
    transaction = Transaction(uuid.uuid4().hex, _boot_id(), deadline_ns, changes)
    config.write_json(_journal(), asdict(transaction))
    try:
        systemd.arm_recovery_timer(transaction.transaction_id)
    except VpnError:
        _remove(_journal())
        systemd.cancel_recovery_timer(transaction.transaction_id)
        raise
    return transaction


def _pending_report(transaction: Transaction) -> dict[str, Any]:
    return {
        "transaction_id": transaction.transaction_id,
        "transaction_state": "pending",
        "timeout_seconds": TIMEOUT_SECONDS,
    }


@contextmanager
def main_operation() -> Iterator[None]:
    """Serialize a confirmed main VPN action against the rollback worker."""
    with config.change_lock(_lock()):
        if _read_pending() is not None:
            raise BusyError("Recovery pending. Confirm or roll back the transaction first.")
        yield


def start_main(apply: Callable[[str], dict[str, Any]]) -> dict[str, Any]:
    with main_operation():
        return start_network({"main": True}, apply)


def start_network(
    changes: dict[str, Any],
    apply: Callable[[str], dict[str, Any]],
    *,
    confirm: bool = True,
    include_deadline: bool = False,
) -> dict[str, Any]:
    """Caller holds main_operation. Journal before any network mutation."""
    if _present(_marker()):
        raise BusyError("A recovery test marker exists. Review local recovery.")
    transaction = _begin(changes)
    try:
        report = apply(transaction.transaction_id)
        if time.monotonic_ns() >= transaction.deadline_ns:
            raise VpnError("Network application exceeded the recovery deadline.")
    except (VpnError, OSError):
        _restore(transaction)
        systemd.cancel_recovery_timer(transaction.transaction_id)
        raise
    if not confirm:
        _remove(_journal())
        systemd.cancel_recovery_timer(transaction.transaction_id)
        return report
    result = {"warning": EMERGENCY_WARNING, **report, **_pending_report(transaction)}
    if include_deadline:
        result["deadline_ns"] = transaction.deadline_ns
    return result


def _pending_for(transaction_id: str) -> Transaction:
    if not _valid_id(transaction_id):
        raise InputError("Invalid recovery transaction ID.")
    transaction = _read_pending()
    if transaction is None or transaction.transaction_id != transaction_id:
        raise InputError("Recovery transaction ID is stale or unknown.")
    return transaction


def finish(transaction_id: str, *, confirm: bool) -> dict[str, str]:
    with config.change_lock(_lock()):
        transaction = _pending_for(transaction_id)
        if confirm:
            if transaction.boot_id != _boot_id() or time.monotonic_ns() >= transaction.deadline_ns:
                raise InputError("Recovery deadline passed. Run vpn rollback with its ID.")
            if "main" in transaction.changes:
                from vpn_manager.services.main_vpn import verify

                verify(transaction.transaction_id)
                if time.monotonic_ns() >= transaction.deadline_ns:
                    raise InputError("Recovery deadline passed. Run vpn rollback with its ID.")
            elif "direct" in transaction.changes:
                from vpn_manager.services.exclusions import verify

                verify(transaction.changes["direct"])
                if time.monotonic_ns() >= transaction.deadline_ns:
                    raise InputError("Recovery deadline passed. Run vpn rollback with its ID.")
            elif "public_admin" in transaction.changes:
                from vpn_manager.services.public_admin import verify

                verify(transaction.changes["public_admin"])
                if time.monotonic_ns() >= transaction.deadline_ns:
                    raise InputError("Recovery deadline passed. Run vpn rollback with its ID.")
            elif "main_update" in transaction.changes:
                raise InputError("This change completes automatically. Wait or roll it back.")
            elif _marker().exists() == transaction.marker_before:
                raise VpnError("Recovery test did not finish applying. Run vpn rollback.")
            _remove(_journal())
        else:
            _restore(transaction)
        systemd.cancel_recovery_timer(transaction_id)
        return {
            "transaction_id": transaction_id,
            "transaction_state": "confirmed" if confirm else "rolled_back",
        }


def emergency() -> dict[str, str]:
    with config.change_lock(_lock()):
        transaction = _read_pending()
        if transaction is None:
            return {"transaction_state": "idle", "warning": EMERGENCY_WARNING}
        _restore(transaction)
        return {
            "transaction_id": transaction.transaction_id,
            "transaction_state": "rolled_back",
            "warning": EMERGENCY_WARNING,
        }


def restore_pending(transaction_id: str | None = None) -> bool:
    """Restore during boot, or only for the matching timer instance."""
    if transaction_id is not None and not _valid_id(transaction_id):
        raise InputError("Invalid recovery transaction ID.")
    with config.change_lock(_lock()):
        transaction = _read_pending()
        if transaction is None or transaction_id not in (None, transaction.transaction_id):
            return False
        _restore(transaction)
        return True
