"""Read desktop entries and manage owner-owned XFCE menu overrides."""

import hashlib
import os
import re
import shlex
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from vpn_manager import config
from vpn_manager.errors import InputError, VpnError

DESKTOP_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,199}\.desktop")
MARKER = "# VPN Manager Exclude App "
LAUNCHER = "/usr/local/bin/vpn"
INDIRECT = {"bash", "dash", "sh", "zsh", "env", "snap", "flatpak", "gtk-launch",
            "xdg-open", "gio", "dbus-send", "systemctl", "systemd-run"}
APP_ENV = ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME",
           "XDG_DATA_DIRS", "XDG_CONFIG_DIRS", "LANG", "LC_ALL", "XDG_CURRENT_DESKTOP")


def app_dir() -> Path:
    path = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local/share"))
    return (path if path.is_absolute() else Path.home() / ".local/share") / "applications"


def _managed(text: str) -> bool:
    header, _, body = text.partition("\n")
    return header == MARKER + hashlib.sha256(body.encode()).hexdigest()


@dataclass(frozen=True)
class Entry:
    id: str
    path: Path
    text: str
    fields: dict[str, str]

    def command_program(self) -> str:
        return shlex.split(self.fields["Exec"])[0]

    def reason(self) -> str:
        if self.path.is_relative_to(app_dir()):
            return "Existing user launcher"
        if self.fields.get("DBusActivatable") == "true":
            return "D-Bus activation"
        if self.fields.get("Terminal") == "true":
            return "Terminal launcher"
        try:
            command = shlex.split(self.fields.get("Exec", ""))
            if not command or "%k" in self.fields["Exec"] or "Path" in self.fields:
                return "Unsupported Exec or working directory"
            executable(command[0])
            if self.fields.get("TryExec"):
                executable(self.fields["TryExec"])
        except (ValueError, InputError):
            return "Executable unavailable or uses a broker"
        return ""

    def overlay(self) -> str:
        # XFCE expands field codes, quoting and file/URL arguments before opening vpn.
        lines = []
        in_entry = False
        for line in self.text.splitlines():
            if line.startswith("["):
                in_entry = line == "[Desktop Entry]"
            if in_entry and line.startswith("Exec="):
                lines.append(f"Exec={LAUNCHER} exclude open {self.id} -- {line[5:]}")
            elif in_entry and not line.startswith("Actions="):
                lines.append(line)
        body = "\n".join(lines) + "\n"
        return MARKER + hashlib.sha256(body.encode()).hexdigest() + "\n" + body


def executable(program: str) -> str:
    path = shutil.which(program, path="/usr/local/bin:/usr/bin:/bin")
    if path is None or not Path(path).is_absolute():
        raise InputError("Desktop executable unavailable.")
    resolved = Path(path).resolve()
    if (Path(path).name in INDIRECT or resolved.name in INDIRECT
            or Path(path).is_relative_to("/snap") or resolved.is_relative_to("/snap")):
        raise InputError("Desktop executable uses an external launcher.")
    return path


def entries() -> dict[str, Entry]:
    roots = [app_dir(), *(
        Path(value) / "applications"
        for value in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
        if value.startswith("/")
    )]
    result = {}
    seen = set()
    for root in roots:
        for path in sorted(root.rglob("*.desktop")):
            identifier = path.relative_to(root).as_posix().replace("/", "-")
            if identifier in seen or not DESKTOP_ID.fullmatch(identifier):
                continue
            try:
                if not path.is_file() or path.stat().st_size > 256 * 1024:
                    continue
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            if root == roots[0] and _managed(text):
                continue
            seen.add(identifier)
            fields = {}
            in_entry = False
            for line in text.splitlines():
                if line.startswith("["):
                    in_entry = line == "[Desktop Entry]"
                if in_entry and "=" in line and not line.startswith("#"):
                    key, _, value = line.partition("=")
                    fields[key] = value
            if fields.get("Type") == "Application" and fields.get("Hidden") != "true":
                result[identifier] = Entry(identifier, path, text, fields)
    return result


def list_apps() -> list[dict[str, str]]:
    return [
        {"id": app.id, "name": app.fields.get("Name", app.id), "unavailable": app.reason()}
        for app in sorted(entries().values(), key=lambda entry: entry.id)
    ]


def select(identifier: str) -> Entry:
    app = entries().get(identifier)
    if app is None:
        raise InputError("Desktop app not found. Run vpn exclude apps.")
    if reason := app.reason():
        raise InputError(f"Desktop app cannot be managed: {reason}.")
    path = app_dir() / identifier
    try:
        if path.is_symlink() or (path.exists() and not _managed(path.read_text(encoding="utf-8"))):
            raise InputError("A user launcher already occupies this desktop ID.")
    except (OSError, UnicodeError):
        raise InputError("The user launcher cannot be verified.") from None
    return app


def publish(app: Entry) -> None:
    directory = app_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / app.id
    content = app.overlay()
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory) as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
        try:
            os.link(stream.name, path)
        except FileExistsError:
            if path.is_symlink() or not _managed(path.read_text(encoding="utf-8")):
                raise VpnError("Desktop launcher changed. Review the user launcher before enabling.")
            config.write_file(path, content, mode=0o644)
        config.sync_directory(directory)


def withdraw(identifier: str) -> None:
    if not DESKTOP_ID.fullmatch(identifier):
        raise InputError("Invalid desktop app ID.")
    path = app_dir() / identifier
    if path.is_symlink() or not path.is_file():
        return
    if _managed(path.read_text(encoding="utf-8")):
        path.unlink()
        config.sync_directory(path.parent)
