import asyncio
import os
import shutil
import subprocess
from collections.abc import Sequence

from vpn_manager.errors import PermissionError, VpnError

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
            check=False,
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


async def start_process(arguments: Sequence[str]) -> asyncio.subprocess.Process:
    """Start a child supervised by a systemd service and discard its raw logs."""
    program = arguments[0]
    path = executable(program)
    if path is None:
        raise VpnError(f"Program {program} belum tersedia. Jalankan vpn doctor.")
    return await asyncio.create_subprocess_exec(
        path,
        *arguments[1:],
        env=SYSTEM_ENV,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def run_terminal(
    path: str,
    arguments: Sequence[str],
    *,
    timeout_seconds: float,
    environment: dict[str, str],
    data: str | None = None,
    quiet: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Capture the widget's result while it renders directly to the owner's terminal."""
    if os.geteuid() == 0:
        raise PermissionError("Run vpn menu as the owner without sudo.")
    try:
        return subprocess.run(
            [path, *arguments],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL if quiet else None,
            text=True,
            timeout=timeout_seconds,
            env=environment,
            check=False,
        )
    except OSError:
        raise VpnError("Cannot run Gum. Check your installation.") from None


def start_shortcut_monitor(launcher: str) -> None:
    """Keep the owner's XFCE environment, independent of terminal lifetime."""
    subprocess.Popen(
        [launcher, "--watch-shortcuts"],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
