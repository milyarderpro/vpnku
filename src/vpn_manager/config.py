import fcntl
import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from vpn_manager.errors import BusyError, VpnError

SETTINGS_DIR = Path("/etc/vpn-manager")
PROFILES_DIR = SETTINGS_DIR / "profiles"
RUNTIME_DIR = Path("/run/vpn-manager")
STATE_DIR = Path("/var/lib/vpn-manager")
SETTINGS_FILE = SETTINGS_DIR / "settings.json"
LOCK_FILE = RUNTIME_DIR / "changes.lock"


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


def owner_uid() -> int:
    settings = read_json(SETTINGS_FILE)
    uid = settings.get("owner_uid") if isinstance(settings, dict) else None
    if type(uid) is not int or uid <= 0:
        raise VpnError("Identitas pemilik tidak valid. Jalankan ulang installer.")
    return uid


@contextmanager
def change_lock(path: Path = LOCK_FILE, *, shared: bool = False) -> Iterator[None]:
    """Keep health results tied to one profile state and reject concurrent writers."""
    try:
        lock = path.open("a", encoding="ascii")
    except OSError:
        raise VpnError("Kunci perubahan tidak tersedia. Periksa instalasi VPN Manager.") from None
    with lock:
        try:
            mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
            fcntl.flock(lock, mode | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BusyError(
                "Ada pemeriksaan atau perubahan VPN yang berjalan. Coba lagi."
            ) from None
        yield
