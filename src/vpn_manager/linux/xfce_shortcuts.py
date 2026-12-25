"""Synchronize XFCE launcher copies as their owner, never as the admin."""

import os
import re
import shlex
import stat
import tempfile
import time
from pathlib import Path

from vpn_manager import config
from vpn_manager.errors import BusyError, VpnError
from vpn_manager.linux import desktop_apps as apps
from vpn_manager.linux.commands import start_shortcut_monitor

PREFIX = f"{apps.LAUNCHER} exclude open "
AUTOSTART = (
    "[Desktop Entry]\nType=Application\nName=VPN Manager shortcuts\n"
    f"Exec={apps.LAUNCHER} --watch-shortcuts\nOnlyShowIn=XFCE;\n"
)
LIMIT = 256 * 1024


def _config() -> Path:
    root = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    return root if root.is_absolute() else Path.home() / ".config"


def _desktop() -> Path:
    try:
        lines = (_config() / "user-dirs.dirs").read_text().splitlines()
    except FileNotFoundError:
        return Path.home() / "Desktop"
    for line in lines:
        match = re.fullmatch(r'XDG_DESKTOP_DIR="([^"]+)"', line)
        if match:
            path = Path(match[1].replace("$HOME/", str(Path.home()) + "/", 1))
            if path.is_absolute():
                return path
    return Path.home() / "Desktop"


def _copies():
    desktop = _desktop()
    if desktop != Path.home() and not desktop.is_symlink():
        yield from desktop.glob("*.desktop")
    panel = _config() / "xfce4/panel"
    if not panel.is_symlink():
        for folder in panel.glob("launcher-*"):
            if not folder.is_symlink():
                yield from folder.glob("*.desktop")


def _read(path: Path) -> tuple[os.stat_result, str] | None:
    try:
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or info.st_size > LIMIT
            or info.st_mode & 0o002
        ):
            return None
        fd = os.open(path, os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDONLY)
        with os.fdopen(fd, "rb") as stream:
            if os.path.samestat(info, os.fstat(fd)):
                return info, stream.read(LIMIT + 1).decode()
    except (FileNotFoundError, UnicodeError):
        pass
    return None


def _replace(path: Path, info: os.stat_result, text: str) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(text.encode())
            stream.flush()
            os.fchmod(stream.fileno(), info.st_mode & 0o777)
            for key in os.listxattr(path, follow_symlinks=False):
                if key.startswith("user."):
                    os.setxattr(temp, key, os.getxattr(path, key, follow_symlinks=False))
            os.fsync(stream.fileno())
            current = path.lstat()
            if not os.path.samestat(info, current) or current.st_ctime_ns != info.st_ctime_ns:
                raise VpnError("Shortcut changed while saving.")
            os.replace(temp, path)
            config.sync_directory(path.parent)
        finally:
            temp.unlink(missing_ok=True)


def _command(text: str) -> str | None:
    fields = {}
    main = False
    for line in text.splitlines():
        if line.startswith("["):
            main = line == "[Desktop Entry]"
        elif main and "=" in line:
            key, _, value = line.partition("=")
            if key in fields:
                return None
            fields[key] = value
    if (
        fields.get("Type") != "Application"
        or "Path" in fields
        or any(fields.get(k, "").lower() == "true" for k in ("DBusActivatable", "Terminal"))
    ):
        return None
    return fields.get("Exec")


def _rewrite(text: str, active: dict[str, list[str]], withdrawn: str | None) -> str:
    command = _command(text)
    if not command:
        return text
    if command.startswith(PREFIX):
        identifier, sep, original = command[len(PREFIX) :].partition(" -- ")
        if not sep or identifier != withdrawn or not original:
            return text
        if apps._managed(text):
            text = text.partition("\n")[2]
        replacement = original
        action_key = "X-VPNManager-Actions="
        action_value = "Actions="
    else:
        try:
            tokens = shlex.split(command)
        except ValueError:
            return text
        matches = [key for key, template in active.items() if tokens == template]
        if len(matches) != 1:
            return text
        replacement = f"{PREFIX}{matches[0]} -- {command}"
        action_key = "Actions="
        action_value = "X-VPNManager-Actions="
    lines = text.splitlines(keepends=True)
    main = False
    for index, line in enumerate(lines):
        if line.startswith("["):
            main = line.rstrip() == "[Desktop Entry]"
        elif main and line.startswith("Exec="):
            lines[index] = "Exec=" + replacement + line[5 + len(command) :]
        elif main and line.startswith(action_key):
            lines[index] = action_value + line[len(action_key) :]
    return "".join(lines)


def sync(withdrawn: str | None = None) -> bool:
    active = {}
    for path in apps.app_dir().glob("*.desktop"):
        if not apps.DESKTOP_ID.fullmatch(path.name):
            continue
        item = _read(path)
        if item and apps._managed(item[1]):
            command = _command(item[1]) or ""
            prefix = f"{PREFIX}{path.name} -- "
            if command.startswith(prefix):
                active[path.name] = shlex.split(command[len(prefix) :])
    for path in _copies():
        item = _read(path)
        if item:
            info, text = item
            updated = _rewrite(text, active, withdrawn)
            if updated != text:
                _replace(path, info, updated)
    return bool(active)


def refresh(withdrawn: str | None = None) -> None:
    startup = _config() / "autostart/vpn-manager-shortcuts.desktop"
    if sync(withdrawn):
        startup.parent.mkdir(parents=True, exist_ok=True)
        try:
            with startup.open("x") as stream:
                stream.write(AUTOSTART)
        except FileExistsError:
            current = _read(startup)
            if not current or current[1] != AUTOSTART:
                raise VpnError("User autostart entry already exists.")
        start_shortcut_monitor(apps.LAUNCHER)
    elif (item := _read(startup)) and item[1] == AUTOSTART:
        startup.unlink()


def watch() -> None:
    directory = apps.app_dir()
    try:
        with config.change_lock(directory / ".vpn-shortcuts.lock"):
            previous = None
            while Path(__file__).exists():
                time.sleep(1)
                try:
                    paths = [*directory.glob("*.desktop"), *_copies()]
                    snapshot = {p: p.lstat().st_ctime_ns for p in paths}
                    if snapshot != previous:
                        with config.change_lock(directory / ".vpn-manager.lock"):
                            if not sync():
                                return
                        previous = snapshot
                except (OSError, VpnError):
                    previous = None
    except BusyError:
        return
