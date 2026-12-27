"""Additional profile forms and shared profile actions."""

from pathlib import Path

from rich.text import Text

from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.menu_keys import add_key, select_key
from vpn_manager.menu_terminal import Choice, Request, Terminal, one_line
from vpn_manager.menu_views import fields, state, title
from vpn_manager.output import Report, _dns, _reasons, duplicate_ip_fields, schedule_fields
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
    actions += [
        ("location", "Change location"),
        ("key", "Change private key"),
        ("label", "Edit label"),
        proxy_action(row),
    ]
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

    values = {"Public IP": updated.get("public_ip"), "DNS": _dns(updated)}
    if action == "restart" and previous_ip:
        values = {"Previous IP": previous_ip, **values}
    if updated.get("proxy"):
        values["SOCKS5"] = updated["proxy"]
    if proxy_unit:
        values["Proxy state"] = proxy_unit.capitalize()
    if main:
        values["Protection"] = updated["protection"].capitalize()
    ui.message(f"{name} · {state(status).plain}", fields(values), _reasons(updated))
    return None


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
    setting: str | None = None,
) -> str | None:
    if setting is None:
        ui.draw(
            title(f"AUTOSTART · {name}"),
            "Applies to future boots. The current connection stays in place.",
        )
        setting = ui.choose([*autostart_options(config), ("back", "Back")], selected="back")
        if setting not in {"on", "off"}:
            return None
    change("menu-data", role, "autostart", name, setting)
    if role == "main":
        return None
    if setting == "on" and config["autostart_armed"]:
        return "Autostart enabled"
    if setting == "off" and not config["autostart"]:
        return "Autostart disabled"
    raise VpnError(
        "The requested autostart state could not be verified. Check the current profile."
    )


def next_proxy_port(used_ports: set[int]) -> int | None:
    return next((port for port in range(1081, 65536) if port not in used_ports), None)


def reconnect_schedule(
    ui: Terminal, request: Request, change: Request, name: str, role: str
) -> str | None:
    arguments = ("menu-data", role, "schedule", name)
    report = request(*arguments, "status")
    options = [("set", "Scheduled reconnect")]
    duplicate = report.get("auto_resolve_duplicate_ip")
    settings = schedule_fields(report)
    if role == "profile" and duplicate is not None:
        options.append(("duplicate-ip", "Auto Resolve Duplicate IP"))
        settings.update(duplicate_ip_fields(report))
    ui.draw(title(f"RECONNECT · {name}"), fields(settings))
    action = ui.choose([*options, ("back", "Back")], selected="back")
    if action == "duplicate-ip":
        return _set_duplicate_ip(ui, change, name, report)
    if action != "set":
        return None
    ui.draw(title("SCHEDULED RECONNECT"))
    setting = ui.choose(
        [("off", "Off"), *schedule.PRESETS, ("custom", "Custom interval"), ("back", "Back")],
        selected="back",
    )
    if not setting or setting == "back":
        return None
    if setting == "custom":
        ui.draw(title("CUSTOM INTERVAL"))
        unit = ui.choose([("m", "Minutes"), ("h", "Hours"), ("back", "Back")], selected="back")
        if not unit or unit == "back":
            return None
        value = ui.input("Positive whole number")
        if value is None:
            return None
        if not value.strip():
            raise InputError("Enter a positive whole number.")
        setting = value.strip() + unit
    seconds = schedule.parse(setting)
    if seconds == report["scheduled_reconnect"]["interval_seconds"]:
        return None
    if seconds and not ui.confirm(
        "SAVE SCHEDULE", "Save", fields({"Interval": schedule.describe(seconds)}), schedule.WARNING
    ):
        return None
    change(*arguments, setting)
    return "Schedule saved" if seconds else "Schedule disabled"


def _set_duplicate_ip(ui: Terminal, change: Request, name: str, report: Report) -> str | None:
    label = "Auto Resolve Duplicate IP"
    ui.draw(title(label.upper()), fields(duplicate_ip_fields(report)))
    setting = ui.choose([("on", "On"), ("off", "Off"), ("back", "Back")], selected="back")
    if setting not in {"on", "off"}:
        return None
    enable = setting == "on"
    if enable == report["auto_resolve_duplicate_ip"]["enabled"]:
        return None
    args = ("menu-data", "profile", "auto-resolve-duplicate-ip", name, setting)
    if enable:
        if not ui.confirm(
            label.upper(), "Turn On", fields({"Profile": name}), duplicate_ip.WARNING
        ):
            return None
        change(*args, "--apply")
    else:
        change(*args)
    return f"{label} {setting.capitalize()}"


def proxy_action(row: Report) -> Choice:
    status = row.get("proxy_unit")
    if row.get("proxy_port"):
        if status == "active":
            return "proxy-stop", "Stop proxy · closes proxy sessions"
        if row.get("proxy_requested") and status not in TRANSITIONAL:
            return "proxy-stop", "Stop proxy"
        if status not in TRANSITIONAL and row["tunnel_link"] == "up" and row.get("route_protected"):
            return "proxy-start", "Start proxy"
    return "proxy", "Proxy settings"


def change_proxy(ui: Terminal, change: Request, name: str, action: str) -> str | None:
    result = change("menu-data", "profile", "proxy", action, name)
    status = result.get("proxy_unit")
    expected = {"proxy_unavailable", "tunnel_inactive"} if action == "stop" else set()
    reasons = set(result.get("reasons", ()))
    if action == "start" and status == "active" and result["state"] == "healthy" and not reasons:
        return "Proxy started"
    if action == "stop" and status == "inactive" and reasons <= expected:
        return "Proxy stopped"
    ui.message(
        "SOCKS5",
        result.get("proxy") or "",
        (
            result.get("auto_resolve_duplicate_ip", {}).get("status") or status or "Unknown"
        ).capitalize(),
        _reasons(result),
    )
    return None


def proxy_settings(ui: Terminal, change: Request, row: Report, used_ports: set[int]) -> str | None:
    name, port = row["profile"], row.get("proxy_port")
    status = row.get("proxy_unit")
    options = [("add", "Add SOCKS5 port")] if port is None else []
    ui.draw(
        title(f"PROXY SETTINGS · {name}"),
        f"Status  {status.capitalize() if status else 'No port'}",
        row.get("proxy") or "",
    )
    if port and status not in TRANSITIONAL:
        ui.console.print("Connect the profile to start its proxy.")
    if ui.choose([*options, ("back", "Back")]) == "add":
        default = str(next_proxy_port(used_ports) or "")
        value = ui.input("SOCKS5 port", value=default, placeholder="1024–65535")
        if value is not None:
            change("menu-data", "profile", "proxy", "add", name, value.strip())
            return "SOCKS5 port saved"
    return None


def choose_key(
    ui: Terminal,
    request: Request,
    current: str | None,
    online: set[str],
) -> Report | None:
    selected = ""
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
                [*choices, ("back", "Back")], selected=self.selected, search=len(choices) > 10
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
                    ui.message("Cannot find that home directory")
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
                ui.message("Select a .conf file or a folder")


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
    key = None
    if kind == "key":
        key = choose_key(ui, request, current, online)
        if not key or key["name"] == current:
            return None
        arguments = ["change-key", name, key["name"]]
    else:
        path = ConfigFilePicker().choose(ui)
        if path is None:
            return None
        label = ui.input("New location label", value=one_line(path.stem)[:80])
        if label is None:
            return None
        arguments = ["change-location", name, str(path), f"--label={label}"]
    report = request(*arguments, "--dry-run")
    if report.get("requires_key_choice"):
        ui.draw(title("SELECT PRIVATE KEY"), "This file contains a different key.")
        choice = ui.choose(
            [
                ("current", "Keep current key"),
                ("file", "Use file key"),
                ("saved", "Choose saved key"),
                ("back", "Back"),
            ]
        )
        if choice == "saved":
            _, key = select_key(
                ui, request, online, heading="SELECT PRIVATE KEY", current=current, allow_add=False
            )
            if not key:
                return None
            arguments.append(f"--key={key['name']}")
        elif choice in {"current", "file"}:
            arguments.append("--keep-key" if choice == "current" else "--use-file-key")
        else:
            return None
        report = request(*arguments, "--dry-run")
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
        approved = (
            ui.choose([("cancel", "Cancel"), ("apply", "Apply")], hint="Esc Cancel") == "apply"
        )
    if not approved:
        return None
    confirmation = report["confirmation"]
    updated = change(*arguments, "--apply", f"--confirm={confirmation}")
    if updated.get("reconnect"):
        ui.message("Configuration saved", "Profile reconnected and verified.")
        return None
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
