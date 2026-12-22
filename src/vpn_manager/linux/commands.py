import shutil
import subprocess
from collections.abc import Sequence

from vpn_manager.errors import VpnError

SYSTEM_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
SYSTEM_ENV = {"PATH": SYSTEM_PATH, "LC_ALL": "C", "LANG": "C"}
DEFAULT_TIMEOUT_SECONDS = 10


def executable(program: str) -> str | None:
    return shutil.which(program, path=SYSTEM_PATH)


def run(
    arguments: Sequence[str],
    *,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    check: bool = True,
    data: bytes | None = None,
) -> subprocess.CompletedProcess:
    """Run a fixed system program and keep command output out of raised errors."""
    program = arguments[0]
    path = executable(program)
    if path is None:
        raise VpnError(f"Program {program} belum tersedia. Jalankan vpn doctor.")
    stdin_options = {"stdin": subprocess.DEVNULL} if data is None else {"input": data}
    try:
        result = subprocess.run(
            [path, *arguments[1:]],
            capture_output=True,
            timeout=timeout_seconds,
            env=SYSTEM_ENV,
            **stdin_options,
        )
    except subprocess.TimeoutExpired:
        raise VpnError(f"{program} melewati batas waktu. Periksa kondisi mesin.") from None
    except OSError:
        raise VpnError(f"{program} gagal dijalankan. Periksa instalasi dan izin.") from None
    if check and result.returncode != 0:
        raise VpnError(f"{program} gagal. Jalankan vpn doctor untuk memeriksa mesin.")
    return result
