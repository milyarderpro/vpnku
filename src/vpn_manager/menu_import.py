"""Import a profile through the same validation and storage as the CLI."""

from collections.abc import Callable
from dataclasses import dataclass
from itertools import count
from pathlib import Path

from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.linux.socks import LOOPBACK
from vpn_manager.menu_keys import read_new_key, select_key, use_existing_key
from vpn_manager.menu_profile import choose_file, next_proxy_port, report_error
from vpn_manager.menu_terminal import Request, Terminal, one_line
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


def import_profile(
    ui: Terminal,
    request: Request,
    change: Request,
    read_config: Callable[[str], bytes],
    online: set[str],
) -> None:
    path = choose_file(ui)
    if path is None:
        return
    data = read_config(str(path))
    config = parse_wireguard(data, allow_missing_key=True)
    source_flags: list[str] = []
    expected_key = None
    if not config.private_key:
        selected = _import_key(ui, request, path, online)
        if selected is None:
            return
        source_flags, supplied_key, expected_key = selected
        data = supplied_key + data

    profiles = request("list", "--json")["profiles"]
    used_names = {profile["profile"] for profile in profiles}
    used_ports = {
        profile["proxy_port"] for profile in profiles if profile["proxy_port"] is not None
    }
    names = (f"vpn{number:02d}" for number in count(1))
    name = next(name for name in names if name not in used_names)
    suggested_port = next_proxy_port(used_ports)
    settings = ImportSettings(name, one_line(path.stem).replace("-", " ")[:80], suggested_port)
    while _review_settings(ui, settings, suggested_port):
        arguments = settings.arguments() + source_flags
        try:
            preview = request("menu-data", "import-preview", *arguments, data=data)
        except InputError as error:
            report_error(ui, error)
            continue
        if expected_key and preview["client_public_key"] != expected_key["public_key"]:
            raise BusyError("The private key selection changed. Open Import profile again.")
        if (action := _summary(ui, path, preview, bool(config.private_key))) == "edit":
            _edit_settings(ui, settings, suggested_port)
            continue
        if action in {"save", "connect"}:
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
                continue
            _saved(ui, change, result["profile"], connect=action == "connect")
        return


def _import_key(
    ui: Terminal,
    request: Request,
    path: Path,
    online: set[str],
) -> tuple[list[str], bytes, Report | None] | None:
    while True:
        action, key = select_key(ui, request, online, heading=f"SELECT PRIVATE KEY · {path.name}")
        if action == "back":
            return None
        if key is not None:
            return [f"--key={key['name']}"], b"", key
        try:
            new = read_new_key(ui)
            if new is None:
                continue
            name, value = new
            preview = request("menu-data", "key-preview", "keys", "add", name, data=value)
            key = preview["key"]
            if preview["created"]:
                return [f"--new-key={name}"], value, key
            if use_existing_key(ui, key):
                return [f"--key={key['name']}"], b"", key
        except InputError as error:
            report_error(ui, error)


def _review_settings(ui: Terminal, settings: ImportSettings, suggested_port: int | None) -> bool:
    while True:
        ui.draw(
            title("PROFILE SETTINGS"),
            fields(
                {
                    "Profile": settings.name,
                    "Label": settings.label,
                    "SOCKS5": str(settings.port) if settings.port is not None else "Off",
                    "Autostart": "Off",
                }
            ),
        )
        option = ui.choose(
            [("continue", "Continue"), ("edit", "Edit settings"), ("cancel", "Cancel")],
            hint="Esc Cancel",
        )
        if option != "edit":
            return option == "continue"
        _edit_settings(ui, settings, suggested_port)


def _edit_settings(ui: Terminal, settings: ImportSettings, suggested_port: int | None) -> None:
    while True:
        ui.draw(title("EDIT PROFILE SETTINGS"))
        action = ui.choose(
            [
                ("name", f"Profile ID  ·  {settings.name}"),
                ("label", f"Label  ·  {settings.label}"),
                ("port", f"SOCKS5  ·  {settings.port or 'Off'}"),
                ("back", "Back"),
            ]
        )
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
            else:
                return
        except InputError as error:
            report_error(ui, error)


def _summary(ui: Terminal, path: Path, preview: Report, from_file: bool) -> str | None:
    port = preview["proxy_port"]
    ui.draw(
        title("IMPORT SUMMARY"),
        fields(
            {
                "File": one_line(path.name),
                "Profile": preview["profile"],
                "Label": preview["label"],
                "Private key": preview["key_name"] + (" · From file" if from_file else ""),
                "Endpoint": preview["endpoint"],
                "SOCKS5": f"socks5://{LOOPBACK}:{port}" if port is not None else "Off",
                "Autostart": "Off",
            }
        ),
    )
    return ui.choose(
        [
            ("save", "Save"),
            ("connect", "Save & Connect"),
            ("edit", "Edit settings"),
            ("cancel", "Cancel"),
        ],
        hint="Esc Cancel",
    )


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
