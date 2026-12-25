"""Import a profile through the same validation and storage as the CLI."""

from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path

from rich.text import Text

from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.linux.socks import LOOPBACK
from vpn_manager.menu_keys import read_new_key, rename_key, select_key, use_existing_key
from vpn_manager.menu_profile import ConfigFilePicker, next_proxy_port
from vpn_manager.menu_terminal import Request, Terminal, one_line, report_error
from vpn_manager.menu_views import fields, state, title
from vpn_manager.messages import error_text
from vpn_manager.output import Report, _dns, _reasons
from vpn_manager.services.profiles import validate_label, validate_profile_name
from vpn_manager.wg_config import parse_wireguard, validate_proxy_port


@dataclass
class ImportSettings:
    name: str
    label: str
    port: int | None

    def arguments(self) -> list[str]:
        args = ["import", "-", self.name, f"--label={self.label}"]
        if self.port is not None:
            args.append(f"--port={self.port}")
        return args


@dataclass(frozen=True)
class ImportKey:
    argument: str
    public_key: str
    focus: str
    data: bytes = field(default=b"", repr=False)


def import_profile(
    ui: Terminal,
    request: Request,
    change: Request,
    read_config: Callable[[str], bytes],
    online: set[str],
) -> None:
    picker = ConfigFilePicker()
    while (path := picker.choose(ui)) is not None:
        try:
            data = read_config(str(path))
            from_file = bool(parse_wireguard(data, allow_missing_key=True).private_key)
        except InputError as error:
            report_error(ui, error)
            continue

        settings = None
        suggested_port = None
        selected = ""
        while True:
            key = None if from_file else _import_key(ui, request, path, online, selected)
            if not from_file and key is None:
                break
            if settings is None:
                settings = _suggest_settings(request, path)
                suggested_port = settings.port
            if _review_import(ui, request, change, path, settings, suggested_port, data, key):
                return
            if key is None:
                break
            selected = key.focus


def _suggest_settings(request: Request, path: Path) -> ImportSettings:
    profiles = request("list", "--json")["profiles"]
    used_names = {profile["profile"] for profile in profiles}
    used_ports = {
        profile["proxy_port"] for profile in profiles if profile["proxy_port"] is not None
    }
    names = (f"vpn{number:02d}" for number in count(1))
    name = next(name for name in names if name not in used_names)
    return ImportSettings(
        name, one_line(path.stem).replace("-", " ")[:80], next_proxy_port(used_ports)
    )


def _import_key(
    ui: Terminal, request: Request, path: Path, online: set[str], selected: str
) -> ImportKey | None:
    while True:
        action, key = select_key(
            ui,
            request,
            online,
            heading=f"SELECT PRIVATE KEY · {path.name}",
            allow_rename=True,
            selected=selected,
        )
        if action == "back":
            return None
        if key is not None:
            return ImportKey(f"--key={key['name']}", key["public_key"], key["public_key"])
        selected = f":{action}"
        try:
            if action == "rename":
                _, key = select_key(
                    ui, request, online, heading="RENAME SAVED KEY", allow_add=False
                )
                if key is not None:
                    rename_key(ui, request, key)
                    selected = key["public_key"]
                continue

            new = read_new_key(ui)
            if new is None:
                continue
            name, value = new
            preview = request("menu-data", "key-preview", "keys", "add", name, data=value)
            key = preview["key"]
            if preview["created"]:
                return ImportKey(f"--new-key={name}", key["public_key"], ":add", value)
            if use_existing_key(ui, key):
                return ImportKey(f"--key={key['name']}", key["public_key"], key["public_key"])
        except VpnError as error:
            report_error(ui, error)


def _review_import(
    ui: Terminal,
    request: Request,
    change: Request,
    path: Path,
    settings: ImportSettings,
    suggested_port: int | None,
    data: bytes,
    key: ImportKey | None,
) -> bool:
    if key is not None:
        data = key.data + data
    selected = "cancel"
    while True:
        arguments = settings.arguments()
        if key is not None:
            arguments.append(key.argument)
        preview, warning = None, ""
        try:
            preview = request("menu-data", "import-preview", *arguments, data=data)
        except InputError as error:
            warning = one_line(error_text(str(error)))
        if (
            preview is not None
            and key is not None
            and preview["client_public_key"] != key.public_key
        ):
            raise BusyError("The private key selection changed. Open Import profile again.")

        action = _summary(ui, path, settings, preview, warning, key is None, selected)
        if action == "edit":
            _edit_settings(ui, settings, suggested_port)
            selected = "edit"
            continue
        if action in {None, "cancel"}:
            return action == "cancel"
        if preview is not None and action in {"save", "connect"}:
            try:
                result = change(
                    "menu-data",
                    "import-save",
                    preview["client_public_key"],
                    preview["key_name"],
                    *arguments,
                    data=data,
                )
            except InputError as error:
                report_error(ui, error)
                selected = "cancel"
                continue
            _saved(ui, change, result["profile"], connect=action == "connect")
            return True


def _edit_settings(ui: Terminal, settings: ImportSettings, suggested_port: int | None) -> None:
    selected = ""
    while True:
        ui.draw(title("EDIT PROFILE SETTINGS"))
        action = ui.choose(
            [
                ("name", f"Profile ID  ·  {settings.name}"),
                ("label", f"Label  ·  {settings.label}"),
                ("port", f"SOCKS5  ·  {settings.port or 'Off'}"),
                ("back", "Back"),
            ],
            selected=selected,
        )
        if action is None or action == "back":
            return
        selected = action
        try:
            if action == "name":
                value = ui.input("Profile ID", value=settings.name)
                if value is not None:
                    settings.name = validate_profile_name(value.strip())
            elif action == "label":
                value = ui.input("Profile label", value=settings.label)
                if value is not None:
                    settings.label = validate_label(value)
            elif action == "port":
                value = ui.input(
                    "SOCKS5 port · blank turns it off",
                    value=str(settings.port or ""),
                    placeholder=str(suggested_port or ""),
                )
                if value is not None:
                    settings.port = validate_proxy_port(value.strip()) if value.strip() else None
        except InputError as error:
            report_error(ui, error)


def _summary(
    ui: Terminal,
    path: Path,
    settings: ImportSettings,
    preview: Report | None,
    warning: str,
    from_file: bool,
    selected: str,
) -> str | None:
    port = preview["proxy_port"] if preview is not None else settings.port
    values = {
        "File": one_line(path.name),
        "Profile": preview["profile"] if preview is not None else settings.name,
        "Label": preview["label"] if preview is not None else settings.label,
        "SOCKS5": f"socks5://{LOOPBACK}:{port}" if port is not None else "Off",
        "Autostart": "Off",
    }
    actions = [("cancel", "Cancel"), ("edit", "Edit settings")]
    if preview is not None:
        values["Private key"] = preview["key_name"] + (" · From file" if from_file else "")
        values["Endpoint"] = preview["endpoint"]
        actions += [("save", "Save"), ("connect", "Save & Connect")]
    ui.draw(title("REVIEW & SAVE"), fields(values), Text(warning, style="yellow"))
    return ui.choose(actions, selected=selected)


def _saved(ui: Terminal, change: Request, name: str, *, connect: bool) -> None:
    if not connect:
        ui.message("Profile saved", name)
        return
    try:
        report = change("menu-data", "profile", "up", name)
    except VpnError as error:
        ui.message("Profile saved · connection failed", name, one_line(error_text(str(error))))
        return
    label = state("healthy").plain if report.get("state") == "healthy" else "connection unverified"
    ui.message(
        f"Profile saved · {label}",
        name,
        fields(
            {
                "Public IP": report.get("public_ip"),
                "DNS": _dns(report),
                "SOCKS5": report.get("proxy"),
            }
        ),
        _reasons(report),
    )
