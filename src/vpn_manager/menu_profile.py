"""Additional profile forms and shared profile actions."""

from pathlib import Path

from rich.text import Text

from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.menu_keys import add_key, select_key
from vpn_manager.menu_terminal import Choice, Request, Terminal, one_line
from vpn_manager.menu_views import fields, state, title
from vpn_manager.output import Report, _reasons
from vpn_manager.services import duplicate_ip, schedule

TRANSITIONAL = {"activating", "deactivating", "reloading", "maintenance"}


def profile_actions(row: Report) -> list[Choice]:
    if row.get("replacement_pending"):
        return [("recover", "Recover profile")]
    if row["tunnel_unit"] in TRANSITIONAL:
        return []
    connected = row["tunnel_unit"] == "active" or row.get("tunnel_link") == "up"
    actions = (
        [("down", "Disconnect · closes sessions"), ("restart", "Restart · interrupts sessions")]
        if connected
        else [("up", "Connect")]
    )
    if not connected and row.get("desired_up"):
        actions.append(("down", "Pause reconnect · closes sessions"))
    if (
        not connected
        and not row.get("desired_up")
        and row.get("proxy_unit") not in TRANSITIONAL | {"active"}
    ):
        actions.append(("delete", "Delete profile"))
    return actions


def connection(
    ui: Terminal,
    change: Request,
    row: Report,
    main: Report | None,
    action: str,
) -> str | None:
    name = row["profile"]
    role = "main" if main else "profile"
    label = {
        "down": "Disconnect",
        "restart": "Restart",
        "up": "Connect",
        "recover": "Recover profile",
    }[action]
    previous_ip = row.get("public_ip")
    if main or action == "recover":
        details = {"Connection": row.get("tunnel_link"), "Public IP": previous_ip}
        if main:
            details["Protection"] = main["protection"].capitalize()
            description = (
                "The main VPN connection may be interrupted. Keep Tailscale or the console open."
                if action != "down"
                else "Internet returns to the default network and uses your original public IP."
            )
        else:
            description = "Restore the previous configuration and keep this profile offline."
        if not ui.confirm(f"{label} · {name}", label, fields(details), description):
            return None
    result = change("menu-data", role, action, name)
    updated = result.get("main_vpn", result)
    status = updated.get("connection", updated.get("state"))
    reasons = set(updated.get("reasons", ()))
    proxy_unit = updated.get("proxy_unit")
    if main and action == "down" and updated.get("protection") == "default":
        return "Disconnected · Default network"
    if main and action in {"up", "restart"} and status == "verified":
        label = "Restarted" if action == "restart" else "Connected"
        return f"{label} · {updated['public_ip']}"
    if not main and action in {"up", "restart"} and status == "healthy" and not reasons:
        if action == "restart" and previous_ip:
            return f"Restarted · previous IP {previous_ip}"
        return "Restarted" if action == "restart" else "Connected"
    if (
        not main
        and action == "down"
        and status == "inactive"
        and proxy_unit in {None, "inactive"}
        and not updated.get("desired_up")
        and reasons <= {"tunnel_inactive"}
    ):
        return "Disconnected"

    summary = [state(status).plain]
    if proxy_unit:
        summary.append(f"Proxy {proxy_unit}")
    if reasons:
        summary.append(_reasons(updated))
    return " · ".join(summary)


def autostart_options(config: Report) -> list[Choice]:
    options = []
    if not config["autostart_armed"]:
        options.append(("on", "Enable autostart"))
    if config["autostart"]:
        options.append(("off", "Disable autostart"))
    return options


def autostart(
    ui: Terminal,
    change: Request,
    name: str,
    role: str,
    config: Report,
) -> str | None:
    options = autostart_options(config)
    if role == "profile" and len(options) == 1:
        setting = options[0][0]
    else:
        ui.draw(
            title(f"AUTOSTART · {name}"),
            "Applies to future boots. The current connection stays in place.",
        )
        setting = ui.choose([*options, ("back", "Back")], selected="back")
        if setting not in {"on", "off"}:
            return None
    change("menu-data", role, "autostart", name, setting)
    if role == "main":
        return f"Autostart {setting}"
    if setting == "on" and config["autostart_armed"]:
        return "Autostart enabled"
    if setting == "off" and not config["autostart"]:
        return "Autostart disabled"
    raise VpnError(
        "The requested autostart state could not be verified. Check the current profile."
    )


def next_proxy_port(used_ports: set[int]) -> int | None:
    return next((port for port in range(1081, 65536) if port not in used_ports), None)


def interval_label(seconds: int) -> str:
    if not seconds:
        return "Off"
    return f"{seconds // 60}m" if seconds % 3600 else f"{seconds // 3600}h"


def reconnect_schedule(
    ui: Terminal, change: Request, name: str, role: str, config: Report
) -> str | None:
    current = config["scheduled_reconnect"]["interval_seconds"]
    choices = [("off", "Off"), *schedule.PRESETS, ("custom", "Custom interval"), ("back", "Back")]
    selected = interval_label(current).lower()
    if selected not in dict(choices):
        selected = "custom"
    custom = interval_label(current) if selected == "custom" else ""
    while True:
        ui.draw(title(f"SCHEDULE · {name} · {interval_label(current)}"), schedule.WARNING)
        choice = ui.choose(choices, selected=selected)
        if not choice or choice == "back":
            return None
        selected = choice
        while True:
            setting = choice
            if choice == "custom":
                value = ui.input("Interval · 30m or 6h", value=custom)
                if value is None:
                    break
                custom = setting = value.strip()
            try:
                seconds = schedule.parse(setting)
            except InputError as error:
                ui.notice(str(error))
                continue
            if seconds == current:
                return None
            if role == "main" and seconds:
                approved = ui.confirm(
                    "SAVE SCHEDULE",
                    "Save",
                    fields({"Interval": schedule.describe(seconds)}),
                    schedule.WARNING,
                )
                if approved is None and choice == "custom":
                    continue
                if not approved:
                    break
            change("menu-data", role, "schedule", name, setting)
            return "Schedule saved" if seconds else "Schedule disabled"


def toggle_duplicate_ip(ui: Terminal, change: Request, name: str, config: Report) -> str | None:
    args = ("menu-data", "profile", "auto-resolve-duplicate-ip", name)
    if config["auto_resolve_duplicate_ip"]["enabled"]:
        change(*args, "off")
        return "Auto Resolve Off"
    if not ui.confirm(
        "AUTO RESOLVE DUPLICATE IP", "Turn On", fields({"Profile": name}), duplicate_ip.WARNING
    ):
        return None
    change(*args, "on", "--apply")
    return "Auto Resolve On"


def proxy_action(row: Report) -> Choice:
    port = row.get("proxy_port")
    if not port:
        return "proxy", "Add SOCKS5 port"
    status = row.get("proxy_unit")
    value = f"{(status or 'unknown').capitalize()} · {port}"
    if status not in TRANSITIONAL:
        if status == "active" or row.get("proxy_requested"):
            return "proxy-stop", f"Stop proxy    {value}"
        if row["tunnel_link"] == "up" and row.get("route_protected"):
            return "proxy-start", f"Start proxy   {value}"
    return "proxy", f"Proxy         {value}"


def settings_choices(row: Report, config: Report, main: Report | None) -> list[Choice]:
    choices = []
    if main or row["tunnel_unit"] not in TRANSITIONAL:
        choices.extend(
            [
                ("location", f"Location      {config.get('label') or '—'}"),
                ("key", f"Private key   {config.get('key_name') or '—'}"),
            ]
        )
    seconds = config["scheduled_reconnect"]["interval_seconds"]
    choices.append(("schedule", f"Schedule      {interval_label(seconds)}"))
    if main:
        choices.extend(
            [
                ("kill-switch", f"Kill Switch   {main.get('kill_switch', 'on').capitalize()}"),
                ("access", f"Public Access {main['public_access'].capitalize()}"),
            ]
        )
    else:
        duplicate = config["auto_resolve_duplicate_ip"]
        value = f"On · {duplicate['status'].capitalize()}" if duplicate["enabled"] else "Off"
        choices.append(("duplicate-ip", f"Auto Resolve  {value}"))
    value = "On" if config["autostart_armed"] else "Unarmed" if config["autostart"] else "Off"
    choices.append(("autostart", f"Autostart     {value}"))
    if not main and row["tunnel_unit"] not in TRANSITIONAL:
        choices.extend([proxy_action(row), ("label", "Edit label")])
    return choices


def change_proxy(ui: Terminal, change: Request, name: str, action: str) -> str | None:
    if action == "stop" and not ui.confirm(
        "STOP PROXY", "Stop proxy", name, "Active proxy sessions may close."
    ):
        return None
    result = change("menu-data", "profile", "proxy", action, name)
    status = result.get("proxy_unit")
    expected = {"proxy_unavailable", "tunnel_inactive"} if action == "stop" else set()
    reasons = set(result.get("reasons", ()))
    if action == "start" and status == "active" and result["state"] == "healthy" and not reasons:
        return "Proxy started"
    if action == "stop" and status == "inactive" and reasons <= expected:
        return "Proxy stopped"
    observed = result.get("auto_resolve_duplicate_ip", {}).get("status") or status or "Unknown"
    return f"Proxy · {observed.capitalize()} · {_reasons(result) or 'Check Status'}"


def proxy_settings(ui: Terminal, change: Request, row: Report, used_ports: set[int]) -> str | None:
    name, port = row["profile"], row.get("proxy_port")
    status = row.get("proxy_unit")
    if port:
        return "Proxy changing" if status in TRANSITIONAL else "Connect to start the proxy"
    default = str(next_proxy_port(used_ports) or "")
    value = ui.input("Add SOCKS5 port", value=default, placeholder="1024–65535")
    if value is not None:
        change("menu-data", "profile", "proxy", "add", name, value.strip())
        return "SOCKS5 port saved"
    return None


def choose_key(
    ui: Terminal,
    request: Request,
    current: str | None,
    online: set[str],
    selected: str = "",
) -> Report | None:
    while True:
        action, key = select_key(
            ui, request, online, heading="SELECT PRIVATE KEY", current=current, selected=selected
        )
        if action != "add":
            return key
        if (key := add_key(ui, request)) is not None:
            return key
        selected = ":add"


class ConfigFilePicker:
    def __init__(self) -> None:
        self.directory = Path.home() / "VPN-Manager" / "configs"
        self.parents: list[tuple[Path, str]] = []
        self.selected = ""
        self.path_input = ""
        try:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError:
            pass

    def choose(self, ui: Terminal) -> Path | None:
        while True:
            directory = self.directory
            choices = [
                ("parent", "../"),
                ("downloads", "Browse Downloads"),
                ("path", "Enter file or folder path"),
            ]
            try:
                with ui.progress("Loading configuration files…"):
                    paths = sorted(directory.iterdir(), key=lambda path: path.name.casefold())
                    for path in paths:
                        if not path.name.isprintable():
                            continue
                        folder = path.is_dir()
                        if folder or path.suffix == ".conf":
                            choices.append(
                                (str(path), ("Folder  " if folder else "File    ") + path.name)
                            )
                note = ""
            except OSError:
                note = "Cannot open this folder. Enter another path."
            ui.draw(title("SELECT CONFIGURATION"), Text(one_line(str(directory))), note)
            option = ui.choose(
                [*choices, ("back", "Back")],
                selected=self.selected,
                search=len(choices) > 10,
                search_id=str(directory),
            )
            if option in {None, "back"}:
                if not self.parents:
                    return None
                self.directory, self.selected = self.parents.pop()
                continue
            self.selected = option
            if option == "parent":
                path = directory.parent
            elif option == "downloads":
                path = Path.home() / "Downloads"
            elif option == "path":
                value = ui.input(
                    "Configuration file or folder",
                    value=self.path_input,
                    placeholder=str(directory),
                )
                if not value:
                    continue
                self.path_input = value
                try:
                    path = directory / Path(value).expanduser()
                except RuntimeError:
                    ui.notice("Cannot find that home directory")
                    continue
            else:
                path = Path(option)
            if option in {"parent", "downloads"} or path.is_dir():
                if path != directory:
                    self.parents.append((directory, option))
                    self.directory, self.selected = path, ""
            elif path.suffix == ".conf":
                return path
            else:
                ui.notice("Select a .conf file or a folder")


def replacement(
    ui: Terminal,
    request: Request,
    change: Request,
    row: Report,
    config: Report,
    kind: str,
    online: set[str],
) -> str | None:
    name = row["profile"]
    current = config.get("key_name")
    if kind == "key":
        selected = ""
        while key := choose_key(ui, request, current, online, selected):
            if key["name"] == current:
                return None
            selected = key["public_key"]
            args = ["change-key", name, key["name"]]
            preview = request(*args, "--dry-run")
            result = _apply_preview(ui, change, row, args, preview, key)
            if result is not None:
                return result or None
        return None

    picker = ConfigFilePicker()
    labels: dict[Path, str] = {}
    while path := picker.choose(ui):
        while True:
            label = ui.input("New location label", value=labels.get(path, one_line(path.stem)[:80]))
            if label is None:
                break
            labels[path] = label
            args = ["change-location", name, str(path), f"--label={label}"]
            preview = request(*args, "--dry-run")
            if preview.get("requires_key_choice"):
                result = _location_key(ui, request, change, row, args, current, online)
            else:
                result = _apply_preview(ui, change, row, args, preview, None)
            if result is not None:
                return result or None
    return None


def _location_key(
    ui: Terminal,
    request: Request,
    change: Request,
    row: Report,
    args: list[str],
    current: str | None,
    online: set[str],
) -> str | None:
    selected = ""
    focus = ""
    while True:
        ui.draw(title("SELECT PRIVATE KEY"), "This file contains a different key.")
        choice = ui.choose(
            [
                ("current", "Keep current key"),
                ("file", "Use file key"),
                ("saved", "Choose saved key"),
                ("back", "Back"),
            ],
            selected=selected,
        )
        if not choice or choice == "back":
            return None
        selected = choice
        while True:
            key = None
            if choice == "saved":
                _, key = select_key(
                    ui,
                    request,
                    online,
                    heading="SELECT PRIVATE KEY",
                    current=current,
                    allow_add=False,
                    selected=focus,
                )
                if not key:
                    break
                focus = key["public_key"]
                flag = f"--key={key['name']}"
            else:
                flag = "--keep-key" if choice == "current" else "--use-file-key"
            preview = request(*args, flag, "--dry-run")
            result = _apply_preview(ui, change, row, [*args, flag], preview, key)
            if result is not None:
                return result
            if choice != "saved":
                break


def _apply_preview(
    ui: Terminal,
    change: Request,
    row: Report,
    arguments: list[str],
    report: Report,
    key: Report | None,
) -> str | None:
    """Esc returns to the preceding field. Explicit Cancel exits the form."""
    name = row["profile"]
    kind = "location" if arguments[0] == "change-location" else "key"
    if key and report["after"]["client_public_key"] != key["public_key"]:
        raise BusyError("The private key selection changed. Open the key list again.")
    if not report.get("changed"):
        return "Configuration unchanged"
    before, after = report["before"], report["after"]
    values = {
        "Location": f"{before['label'] or '—'} → {after['label'] or '—'}",
        "Endpoint": f"{before['endpoint']} → {after['endpoint']}",
        "Private key": f"{before['key_name']} → {after['key_name']}",
        "Current IP": row.get("public_ip"),
        "SOCKS5 port": row.get("proxy_port"),
    }
    heading = f"CHANGE {'LOCATION' if kind == 'location' else 'PRIVATE KEY'} · {name}"
    if report["reconnect"]:
        approved = ui.confirm(
            heading,
            "Apply & reconnect",
            fields(values),
            "Active sessions may close. The previous configuration is restored on failure.",
        )
    else:
        ui.draw(title(heading), fields(values), "The profile will stay offline.")
        choice = ui.choose([("cancel", "Cancel"), ("apply", "Apply")])
        approved = None if choice is None else choice == "apply"
    if not approved:
        return None if approved is None else ""
    confirmation = report["confirmation"]
    updated = change(*arguments, "--apply", f"--confirm={confirmation}")
    if updated.get("reconnect"):
        return "Configuration saved · reconnected and verified"
    return "Configuration saved"


def edit_label(ui: Terminal, change: Request, row: Report) -> str | None:
    label = ui.input("Edit label  ·  Enter to save", value=row.get("label", ""))
    if label is not None and label != row.get("label", ""):
        change("menu-data", "profile", "label", row["profile"], "--", label)
        return "Label saved"
    return None


def delete_profile(ui: Terminal, change: Request, row: Report) -> None:
    if ui.confirm(
        f"Delete {row['profile']}?",
        "Delete profile",
        fields({"Label": row.get("label"), "SOCKS5 port": row.get("proxy_port")}),
        "This permanently removes the profile. Saved keys are kept.",
    ):
        change("menu-data", "profile", "delete", row["profile"])
        ui.notice(f"{row['profile']} deleted")
