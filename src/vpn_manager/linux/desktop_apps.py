"""Read desktop entries and manage owner-owned XFCE menu overrides."""

import hashlib
import os
import re
import shlex
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from vpn_manager import config
from vpn_manager.errors import InputError, VpnError

DESKTOP_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,199}\.desktop")
MARKER = "# VPN Manager Exclude App "
LAUNCHER = "/usr/local/bin/vpn"
SYSTEM_APP_DIRS = (Path("/usr/local/share/applications"), Path("/usr/share/applications"))
OPEN_FIELDS = {"%f", "%F", "%u", "%U"}
DEPRECATED_FIELDS = {"%d", "%D", "%n", "%N", "%v", "%m"}
INDIRECT = {
    "bash",
    "dash",
    "sh",
    "zsh",
    "env",
    "snap",
    "flatpak",
    "gtk-launch",
    "xdg-open",
    "gio",
    "dbus-send",
    "systemctl",
    "systemd-run",
}
APP_ENV = (
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_CACHE_HOME",
    "XDG_STATE_HOME",
    "XDG_DATA_DIRS",
    "XDG_CONFIG_DIRS",
    "LANG",
    "LC_ALL",
    "XDG_CURRENT_DESKTOP",
)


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

    def command_template(self) -> list[str]:
        command = shlex.split(self.fields.get("Exec", ""))
        if (
            not command
            or "%" in command[0]
            or sum(token in OPEN_FIELDS for token in command[1:]) > 1
            or any(
                token not in OPEN_FIELDS | DEPRECATED_FIELDS | {"%c", "%i"}
                and "%" in token.replace("%%", "")
                for token in command[1:]
            )
        ):
            raise InputError("Unsupported desktop Exec.")
        return command

    def validate_command(self, command: list[str]) -> list[str]:
        program, *tokens = self.command_template()
        expected = executable(program)
        if executable(command[0]) != expected:
            raise InputError("Executable does not match the desktop app.")

        fields = []
        for token in tokens:
            if token == "%i":
                if icon := self.fields.get("Icon"):
                    fields.extend((("--icon",), (icon,)))
            elif token == "%c":
                fields.append(
                    tuple(
                        value
                        for key, value in self.fields.items()
                        if key == "Name" or key.startswith("Name[") and key.endswith("]")
                    )
                )
            elif token in OPEN_FIELDS:
                fields.append(token)
            elif token not in DEPRECATED_FIELDS:
                fields.append((token.replace("%%", "%"),))

        arguments = command[1:]
        fixed_count = sum(isinstance(field, tuple) for field in fields)
        extra = len(arguments) - fixed_count
        if extra < 0 or extra and not any(isinstance(field, str) for field in fields):
            raise InputError("Arguments do not match the desktop app.")
        position = 0
        for field in fields:
            if isinstance(field, tuple):
                valid = arguments[position] in field
                position += 1
            else:
                valid = (field.isupper() or extra <= 1) and all(
                    _file_or_url(arg, allow_url=field in {"%u", "%U"})
                    for arg in arguments[position : position + extra]
                )
                position += extra
            if not valid:
                raise InputError("Arguments do not match the desktop app.")
        return [expected, *arguments]

    def reason(self) -> str:
        if self.path.is_relative_to(app_dir()):
            return "Existing user launcher"
        if not any(self.path.is_relative_to(root) for root in SYSTEM_APP_DIRS):
            return "Outside system desktop directories"
        if self.fields.get("DBusActivatable") == "true":
            return "D-Bus activation"
        if self.fields.get("Terminal") == "true":
            return "Terminal launcher"
        try:
            command = self.command_template()
            if "Path" in self.fields:
                return "Unsupported working directory"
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
    if (
        Path(path).name in INDIRECT
        or resolved.name in INDIRECT
        or Path(path).is_relative_to("/snap")
        or resolved.is_relative_to("/snap")
    ):
        raise InputError("Desktop executable uses an external launcher.")
    return path


def _file_or_url(value: str, *, allow_url: bool) -> bool:
    if not value or not value.isprintable():
        return False
    if Path(value).is_absolute():
        return True
    if not allow_url or any(char.isspace() for char in value):
        return False
    try:
        uri = urlsplit(value)
        if uri.scheme in {"http", "https"}:
            return bool(uri.hostname)
        if uri.scheme == "file":
            return uri.netloc in {"", "localhost"} and Path(uri.path).is_absolute()
        return uri.scheme == "mailto" and bool(uri.path)
    except ValueError:
        return False


def trusted_path(path: Path, *, symlinks: int = 0) -> Path:
    """Resolve system files without traversing directories writable by an app user."""
    if not path.is_absolute() or symlinks > 40:
        raise InputError("Desktop app needs a system-managed source and executable.")
    resolved = Path("/")
    for part in path.parts[1:]:
        node = resolved / part
        metadata = node.lstat()
        if metadata.st_uid != 0:
            raise InputError("Desktop app needs a system-managed source and executable.")
        if stat.S_ISLNK(metadata.st_mode):
            resolved = trusted_path(node.parent / node.readlink(), symlinks=symlinks + 1)
        elif metadata.st_mode & 0o022:
            raise InputError("Desktop app needs a system-managed source and executable.")
        else:
            resolved = resolved.parent if part == ".." else node
    return resolved


def entries(*, system: bool = False, target: str | None = None) -> dict[str, Entry]:
    roots = (
        list(SYSTEM_APP_DIRS)
        if system
        else [
            app_dir(),
            *(
                Path(value) / "applications"
                for value in (
                    os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
                ).split(":")
                if value.startswith("/")
            ),
        ]
    )
    result = {}
    seen = set()
    for root in roots:
        for path in sorted(root.rglob("*.desktop")):
            identifier = path.relative_to(root).as_posix().replace("/", "-")
            if (
                identifier in seen
                or not DESKTOP_ID.fullmatch(identifier)
                or target is not None
                and identifier != target
            ):
                continue
            try:
                source = trusted_path(path) if system else path
                if not source.is_file() or source.stat().st_size > 256 * 1024:
                    continue
                text = source.read_text(encoding="utf-8")
            except (OSError, UnicodeError, InputError):
                continue
            if not system and root == roots[0] and _managed(text):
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


def system_entry(identifier: str) -> Entry:
    if not DESKTOP_ID.fullmatch(identifier):
        raise InputError("An installed desktop app ID is required.")
    app = entries(system=True, target=identifier).get(identifier)
    if app is None or app.reason():
        raise InputError("A system-managed desktop app is required.")
    return app


def list_apps() -> list[dict[str, str]]:
    return [
        {"id": app.id, "name": app.fields.get("Name", app.id), "unavailable": app.reason()}
        for app in sorted(entries().values(), key=lambda entry: entry.id)
    ]


def select(identifier: str) -> Entry:
    app = entries(target=identifier).get(identifier)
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
                raise VpnError(
                    "Desktop launcher changed. Review the user launcher before enabling."
                )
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


def _launcher_records() -> set[Path]:
    journal = config.STATE_DIR / "desktop-launchers.json"
    if not journal.exists():
        return set()
    paths = config.read_json(journal)
    if not isinstance(paths, list) or any(
        not isinstance(value, str)
        or not value.isprintable()
        or not Path(value).is_absolute()
        or not DESKTOP_ID.fullmatch(Path(value).name)
        for value in paths
    ):
        raise VpnError("Invalid desktop launcher record.")
    return {Path(value) for value in paths}


def remember_launcher(directory: str, identifier: str) -> None:
    path = Path(directory)
    if (
        not directory.isprintable()
        or not path.is_absolute()
        or not DESKTOP_ID.fullmatch(identifier)
    ):
        raise InputError("Invalid desktop applications directory.")
    launchers = _launcher_records()
    launcher = path / identifier
    if launcher not in launchers:
        config.write_json(
            config.STATE_DIR / "desktop-launchers.json",
            sorted(map(str, {*launchers, launcher})),
        )


def remaining_launcher(home: Path, xdg_data_home: str) -> str | None:
    directories = [home / ".local/share/applications"]
    if Path(xdg_data_home).is_absolute():
        directories.append(Path(xdg_data_home) / "applications")
    candidates = _launcher_records()
    for directory in directories:
        try:
            candidates.update(
                file for file in directory.iterdir() if DESKTOP_ID.fullmatch(file.name)
            )
        except FileNotFoundError:
            continue
    for path in sorted(candidates):
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                continue
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    continue
                data = stream.read(256 * 1024)
        except FileNotFoundError:
            continue
        launch = f"Exec={LAUNCHER} exclude open {path.name} -- ".encode()
        if data.startswith(MARKER.encode()) or any(
            line.startswith(launch) for line in data.splitlines()
        ):
            return path.name
    return None
