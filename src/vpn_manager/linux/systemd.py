import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from vpn_manager.errors import ReconnectIssue, ServiceStopError, VpnError
from vpn_manager.linux.commands import run
from vpn_manager.linux.socks import PROXY_FAILURE_MESSAGES

SYSTEMD_TIMEOUT_SECONDS = 45
UNIT_DIR = Path("/etc/systemd/system")
CGROUP_DIR = Path("/sys/fs/cgroup")
RECOVERY_BOOT_UNIT = "vpn-manager-recovery-boot.service"
WORKER_MESSAGES = PROXY_FAILURE_MESSAGES | {
    *(f"Reconnect — {issue}" for issue in ReconnectIssue),
    "VPN Manager: endpoint DNS failed.",
    "VPN Manager: automatic connection check failed.",
    "VPN Manager: jaringan siap.",
    "VPN Manager: jaringan dibersihkan.",
    "VPN Manager: pengaturan jaringan gagal.",
    "VPN Manager: pembersihan gagal.",
    "VPN Manager: proxy siap.",
    "VPN Manager: proxy gagal.",
    "VPN Manager: penerusan sesi proxy gagal.",
}
MANAGER_RESULTS = {
    "timeout": "systemd: Layanan melewati batas waktu.",
    "exit-code": "systemd: Proses layanan keluar dengan kode gagal.",
    "signal": "systemd: Proses layanan berhenti karena sinyal.",
    "resources": "systemd: Layanan gagal menyiapkan sumber daya.",
    "protocol": "systemd: Layanan gagal melaporkan kesiapan.",
}
STOP_TIMEOUT_MESSAGES = {
    "Stopping timed out. Terminating.",
    "Stopping timed out. Killing.",
    "State 'stop-sigterm' timed out. Killing.",
    "State 'stop-sigterm' timed out. Skipping SIGKILL.",
    "State 'stop-sigterm' timed out. Aborting.",
}


def service_state(unit: str) -> str:
    result = run(["systemctl", "show", "--property=ActiveState", "--value", unit], check=False)
    state = result.stdout.decode("ascii", errors="replace").strip()
    if result.returncode or state not in {
        "active",
        "inactive",
        "failed",
        "activating",
        "deactivating",
        "reloading",
        "maintenance",
    }:
        raise VpnError("Status systemd tidak bisa dibaca. Periksa layanan di mesin Ubuntu.")
    return state


def change_services(action: str, *units: str) -> None:
    if action not in {"start", "stop", "restart"}:
        raise ValueError("Unexpected systemd action")
    try:
        run(["systemctl", action, *units], timeout_seconds=SYSTEMD_TIMEOUT_SECONDS)
    except VpnError:
        raise VpnError(
            "Unit VPN gagal dijalankan atau dihentikan. Jalankan vpn logs untuk profil terkait."
        ) from None
    if action == "stop" and any(service_state(unit) != "inactive" for unit in units):
        raise VpnError("Unit VPN belum berhenti normal. Periksa vpn logs untuk profil terkait.")


def _stop_properties(unit: str) -> dict[str, str]:
    properties = "ActiveState,MainPID,ControlPID,ControlGroup,Job"
    result = run(["systemctl", "show", f"--property={properties}", unit])
    return dict(line.split("=", 1) for line in result.stdout.decode().splitlines() if "=" in line)


def _cgroup_empty(group: str) -> bool:
    if not group:
        return True
    try:
        events = (CGROUP_DIR / group.lstrip("/") / "cgroup.events").read_text()
    except FileNotFoundError:
        return True
    return "populated 0" in events.splitlines()


def stop_for_recovery(*units: str) -> None:
    """Allow a stopped Failed unit to restart only after its stop job and processes exit."""
    message = "Previous service stop incomplete."
    try:
        previous = [_stop_properties(unit) for unit in units]
        run(["systemctl", "stop", *units], timeout_seconds=SYSTEMD_TIMEOUT_SECONDS)
        failed = []
        for unit, before in zip(units, previous, strict=True):
            after = _stop_properties(unit)
            active = after["ActiveState"]
            if (
                active not in {"inactive", "failed"}
                or after["MainPID"] != "0"
                or after["ControlPID"] != "0"
                or after.get("Job", "") not in {"", "0"}
                or not all(
                    _cgroup_empty(record.get("ControlGroup", "")) for record in (before, after)
                )
            ):
                raise ServiceStopError(message)
            if active == "failed":
                failed.append(unit)
        if failed:
            run(["systemctl", "reset-failed", *failed])
    except (OSError, ValueError, KeyError, VpnError):
        raise ServiceStopError(message) from None


def configure_timer(action: str, unit: str) -> None:
    if action not in {"enable", "disable"}:
        raise ValueError("Unexpected timer action")
    run(["systemctl", action, unit], timeout_seconds=SYSTEMD_TIMEOUT_SECONDS)


def timer_enabled(unit: str) -> bool:
    result = run(["systemctl", "is-enabled", unit], check=False)
    return result.returncode == 0 and result.stdout.strip() == b"enabled"


def require_main_boot_guard() -> None:
    result = run(["systemctl", "show", "--property=Requires", "--value", "network-pre.target"])
    # Ordering after network-pre alone does not propagate a failed guard.
    installed = UNIT_DIR / RECOVERY_BOOT_UNIT
    managers = ("NetworkManager.service", "systemd-networkd.service")
    try:
        required = all(
            (UNIT_DIR / f"{manager}.requires" / RECOVERY_BOOT_UNIT).samefile(installed)
            for manager in managers
        )
    except OSError:
        required = False
    message = "The main VPN boot guard must be enabled before activation."
    if not required or RECOVERY_BOOT_UNIT.encode("ascii") not in result.stdout.split():
        raise VpnError(message)
    enabled = run(["systemctl", "is-enabled", "--quiet", RECOVERY_BOOT_UNIT], check=False)
    if enabled.returncode:
        raise VpnError(message)


def queue_main_lan() -> None:
    run(["systemctl", "start", "--no-block", "vpn-manager-recovery-lan.service"])


def arm_recovery_timer(transaction_id: str) -> None:
    unit = f"vpn-manager-recovery@{transaction_id}.timer"
    try:
        run(["systemctl", "is-enabled", "--quiet", RECOVERY_BOOT_UNIT])
        run(["systemctl", "start", unit])
        result = run(["systemctl", "show", "--property=SubState", "--value", unit])
        if result.stdout.strip() != b"waiting":
            raise VpnError("Recovery timer is not waiting.")
    except VpnError:
        raise VpnError("Recovery timer or boot service unavailable. Test change refused.") from None


def cancel_recovery_timer(transaction_id: str) -> None:
    try:
        run(["systemctl", "stop", "--no-block", f"vpn-manager-recovery@{transaction_id}.timer"])
    except VpnError:
        # The journal was finalized first. An old timer cannot complete any transaction.
        pass


def _safe_event(record: dict, unit: str) -> str | None:
    message = record.get("MESSAGE")
    if record.get("_PID") == "1" and record.get("UNIT") == unit:
        if isinstance(message, str) and message.removeprefix(f"{unit}: ") in STOP_TIMEOUT_MESSAGES:
            return f"{unit} — systemd: Penghentian layanan melewati batas waktu."
        result = record.get("UNIT_RESULT")
        if isinstance(result, str) and result in MANAGER_RESULTS:
            return f"{unit} — {MANAGER_RESULTS[result]}"
    if (
        record.get("_SYSTEMD_UNIT") == unit
        and isinstance(message, str)
        and message in WORKER_MESSAGES
    ):
        return message
    return None


def _events(unit: str) -> list[tuple[int, str]]:
    """Return fixed messages and structured systemd failures without exposing raw entries."""
    result = run(
        [
            "journalctl",
            "--unit",
            unit,
            "--lines",
            "100",
            "--output",
            "json",
            "--no-pager",
            "--output-fields=__REALTIME_TIMESTAMP,MESSAGE,UNIT,UNIT_RESULT,_PID,_SYSTEMD_UNIT",
        ]
    )
    events = []
    for line in result.stdout.decode(errors="replace").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and (event := _safe_event(record, unit)):
            stamp = record.get("__REALTIME_TIMESTAMP", "0")
            micros = int(stamp) if isinstance(stamp, str) and stamp.isdigit() else 0
            events.append((micros, event))
    return events


def read_journal(unit: str) -> list[str]:
    return [message for _, message in _events(unit)]


def timeline(
    units: tuple[str, ...],
    *,
    sources: tuple[str, ...] = ("Tunnel", "Proxy", "SOCKS", "Automatic"),
) -> list[tuple[int, str, str]]:
    """Merge only approved journal messages, preserving the original event time."""
    entries = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for unit, source, events in zip(units, sources, pool.map(_events, units)):
            for stamp, message in events:
                entries.append((stamp, source, message.removeprefix(f"{unit} — ")))
    return sorted(entries, key=lambda entry: entry[0])
