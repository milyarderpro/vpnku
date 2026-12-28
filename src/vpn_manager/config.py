import ctypes
import fcntl
import json
import os
import secrets
import stat
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from os import geteuid
from pathlib import Path
from typing import Any

from vpn_manager.errors import BusyError, VpnError

SETTINGS_DIR = Path("/etc/vpn-manager")
PROFILES_DIR = SETTINGS_DIR / "profiles"
RUNTIME_DIR = Path("/run/vpn-manager")
STATE_DIR = Path("/var/lib/vpn-manager")
SETTINGS_FILE = SETTINGS_DIR / "settings.json"
LOCK_FILE = RUNTIME_DIR / "changes.lock"
PUBLIC_ACCESS_MODES = ("automatic", "restricted", "disabled")


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise VpnError("Pengaturan tidak bisa dibaca. Periksa instalasi dan izin berkas.") from None


def write_file(path: Path, data: str, mode: int = 0o600) -> None:
    """Publish a complete file on the same filesystem and persist its directory entry."""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            try:
                os.fchmod(stream.fileno(), mode)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
                os.replace(temporary, path)
                sync_directory(path.parent)
            finally:
                temporary.unlink(missing_ok=True)
    except OSError:
        raise VpnError("Pengaturan gagal disimpan. Periksa izin dan ruang penyimpanan.") from None


def sync_directory(path: Path) -> None:
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def write_json(path: Path, data: Any) -> None:
    write_file(path, json.dumps(data, ensure_ascii=False) + "\n")


def profile_confirmation_key(*, create: bool = False) -> bytes:
    path = STATE_DIR / "profile-confirmation.key"
    if create:
        # The installer holds the change lock and preserves the key on upgrade.
        try:
            path.lstat()
        except FileNotFoundError:
            write_file(path, secrets.token_hex(32) + "\n")
    try:
        details = path.lstat()
        if (
            not stat.S_ISREG(details.st_mode)
            or stat.S_IMODE(details.st_mode) != 0o600
            or details.st_uid != geteuid()
        ):
            raise ValueError
        with path.open(encoding="ascii") as stream:
            data = stream.read(66)
        if len(data) != 65 or not data.endswith("\n"):
            raise ValueError
        key = bytes.fromhex(data[:-1])
        if len(key) != 32:
            raise ValueError
        return key
    except (OSError, ValueError):
        raise VpnError(
            "Profile confirmation key is unavailable. Check storage and rerun the installer."
        ) from None


def exchange_directories(first: Path, second: Path) -> None:
    """Atomically publish a prepared directory on Linux, keeping the old tree at second."""
    renameat2 = ctypes.CDLL(None, use_errno=True).renameat2
    at_fdcwd, rename_exchange = -100, 2
    if renameat2(at_fdcwd, os.fsencode(first), at_fdcwd, os.fsencode(second), rename_exchange):
        raise VpnError("Profile migration could not publish the new storage.")


def owner_uid() -> int:
    settings = read_json(SETTINGS_FILE)
    uid = settings.get("owner_uid") if isinstance(settings, dict) else None
    if type(uid) is not int or uid <= 0:
        raise VpnError("Identitas pemilik tidak valid. Jalankan ulang installer.")
    return uid


def public_access_default() -> str | None:
    if not SETTINGS_FILE.exists():
        return None
    settings = read_json(SETTINGS_FILE)
    if not isinstance(settings, dict):
        raise VpnError("Invalid Public Access settings.")
    mode = settings.get("public_access")
    if mode is not None and mode not in PUBLIC_ACCESS_MODES:
        raise VpnError("Invalid saved Public Access mode.")
    return mode


def save_public_access_default(mode: str | None) -> None:
    settings = read_json(SETTINGS_FILE)
    if mode is None:
        settings.pop("public_access", None)
    else:
        settings["public_access"] = mode
    write_json(SETTINGS_FILE, settings)


def audit_gate() -> Path:
    return RUNTIME_DIR / "audit-commit.lock"


@contextmanager
def change_lock(
    path: Path = LOCK_FILE,
    *,
    shared: bool = False,
    create: bool = True,
    wait_seconds: float | None = 0,
) -> Iterator[None]:
    """Acquire immediately, poll for a deadline, or queue a writer with None."""
    try:
        lock = path.open("a" if create else "r", encoding="ascii")
    except FileNotFoundError:
        if create:
            raise VpnError(
                "Kunci perubahan tidak tersedia. Periksa instalasi VPN Manager."
            ) from None
        # After boot the first writer creates the runtime lock before changing state.
        yield
        if path.exists():
            raise BusyError("Ada pemeriksaan atau perubahan VPN yang berjalan. Coba lagi.")
        return
    except OSError:
        raise VpnError("Kunci perubahan tidak tersedia. Periksa instalasi VPN Manager.") from None
    with lock:
        mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
        deadline = time.monotonic() + wait_seconds if wait_seconds else None
        while True:
            try:
                if shared and path == LOCK_FILE and audit_gate().exists():
                    # Never wait for the gate with changes.lock held. A queued
                    # conflict writer must be able to drain the existing readers.
                    with audit_gate().open("r") as gate:
                        fcntl.flock(gate, fcntl.LOCK_SH | fcntl.LOCK_NB)
                        fcntl.flock(lock, mode | fcntl.LOCK_NB)
                else:
                    fcntl.flock(lock, mode if wait_seconds is None else mode | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if deadline is None:
                    raise BusyError(
                        "Ada pemeriksaan atau perubahan VPN yang berjalan. Coba lagi."
                    ) from None
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    time.sleep(min(0.05, remaining))
                if time.monotonic() >= deadline:
                    raise BusyError(
                        "VPN lock timeout. Request not started. Refresh and retry."
                    ) from None
        # Never retry the operation itself, including errors from nested locks.
        yield
