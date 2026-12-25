"""Additional profile forms and shared profile actions."""

from pathlib import Path

from rich.text import Text

from vpn_manager.errors import BusyError, VpnError
from vpn_manager.menu_keys import add_key, select_key
from vpn_manager.menu_terminal import Choice, Request, Terminal, one_line
from vpn_manager.menu_views import fields, title
from vpn_manager.messages import error_text
from vpn_manager.output import Report, _dns, _reasons

TRANSITIONAL = {"activating", "deactivating", "reloading", "maintenance"}


def profile_actions(row: Report) -> list[Choice]:
    if row.get("replacement_pending"):
        return [("down", "Recover profile")]
    if row["tunnel_unit"] in TRANSITIONAL:
        return []
    connected = row["tunnel_unit"] == "active" or row.get("tunnel_link") == "up"
    actions = [("down", "Disconnect"), ("restart", "Restart")] if connected else [("up", "Connect")]
    if not connected and row.get("desired_up"):
        actions.append(("down", "Disconnect / pause reconnect"))
    actions += [
        ("location", "Change location"),
        ("key", "Change private key"),
        ("label", "Edit label"),
        ("proxy", "Proxy settings"),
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
) -> None:
    name = row["profile"]
    role = "main" if main else "profile"
    label = {"down": "Disconnect", "restart": "Restart", "up": "Connect"}[action]
    pending = row.get("replacement_pending")
    if pending:
        label = "Recover profile"
    previous_ip = row.get("public_ip")
    if main or action != "up":
        details = {"Connection": row.get("tunnel_link"), "Public IP": previous_ip}
        if main:
            details["Protection"] = main["protection"].capitalize()
            description = (
                "The main VPN connection may be interrupted. Keep Tailscale or the console open."
                if action != "down"
                else "The kill switch stays configured. With protection active, public internet traffic is blocked."
            )
        elif pending:
            description = "Restore the previous configuration and keep this profile offline."
        else:
            description = "Only this profile and its proxy will be interrupted."
        if not ui.confirm(f"{label} · {name}", label, fields(details), description):
            return
    result = change("menu-data", role, action, name)
    updated = result.get("main_vpn", result)
    values = {"Public IP": updated.get("public_ip"), "DNS": _dns(updated)}
    if action == "restart" and previous_ip:
        values = {"Previous IP": previous_ip, **values}
    if updated.get("proxy"):
        values["SOCKS5"] = updated["proxy"]
    if main:
        values["Protection"] = updated["protection"].capitalize()
    status = updated.get("connection", updated.get("state", "unknown"))
    connection_label = {
        "verified": "Online",
        "healthy": "Online",
        "inactive": "Offline",
        "down": "Offline",
    }.get(status, status.capitalize())
    ui.message(f"{name} · {connection_label}", fields(values), _reasons(updated))


def autostart(ui: Terminal, change: Request, name: str, role: str, config: Report) -> None:
    options = []
    if not config["autostart_armed"]:
        options.append(("on", "Enable autostart"))
    if config["autostart"]:
        options.append(("off", "Disable autostart"))
    options.append(("back", "Back"))
    ui.draw(
        title(f"AUTOSTART · {name}"),
        "Applies to future boots. The current connection stays in place.",
    )
    if (setting := ui.choose(options)) in {"on", "off"}:
        change("menu-data", role, "autostart", name, setting)


def next_proxy_port(used_ports: set[int]) -> int | None:
    return next((port for port in range(1081, 65536) if port not in used_ports), None)


def proxy_settings(ui: Terminal, change: Request, row: Report, used_ports: set[int]) -> None:
    name, port = row["profile"], row.get("proxy_port")
    status = row.get("proxy_unit")
    options = []
    if port is None:
        options.append(("add", "Add SOCKS5 port"))
    elif status == "active":
        options.append(("stop", "Stop proxy"))
    elif status not in TRANSITIONAL and row["tunnel_link"] == "up" and row.get("route_protected"):
        options.append(("start", "Start proxy"))
    ui.draw(
        title(f"PROXY SETTINGS · {name}"),
        f"Status  {status.capitalize() if status else 'No port'}",
        row.get("proxy") or "",
    )
    if port and status not in TRANSITIONAL | {"active"} and not options:
        ui.console.print("Connect the profile to start its proxy.")
    option = ui.choose([*options, ("back", "Back")])
    if option == "add":
        default = str(next_proxy_port(used_ports) or "")
        value = ui.input("SOCKS5 port", value=default, placeholder="1024–65535")
        if value is not None:
            result = change("menu-data", "profile", "proxy", "add", name, value.strip())
            ui.message("SOCKS5 port saved", result["proxy"])
    elif option == "start" or (
        option == "stop"
        and ui.confirm("Stop proxy?", "Stop proxy", "Active proxy sessions may close.")
    ):
        result = change("menu-data", "profile", "proxy", option, name)
        ui.message(
            "SOCKS5",
            result.get("proxy") or "",
            (result.get("proxy_unit") or "Unknown").capitalize(),
        )


def choose_key(
    ui: Terminal,
    request: Request,
    change: Request,
    current: str | None,
    online: set[str],
) -> Report | None:
    while True:
        action, key = select_key(ui, request, online, heading="SELECT PRIVATE KEY", current=current)
        if action != "add":
            return key
        if (key := add_key(ui, request, change)) is not None:
            return key


def choose_file(ui: Terminal) -> Path | None:
    directory = Path.home() / "VPN-Manager" / "configs"
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        pass
    while True:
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
        option = ui.choose([*choices, ("back", "Back")], search=len(choices) > 10)
        if option in {None, "back"}:
            return None
        if option == "parent":
            directory = directory.parent
            continue
        if option == "downloads":
            directory = Path.home() / "Downloads"
            continue
        if option == "path":
            value = ui.input("Configuration file or folder", placeholder=str(directory))
            if not value:
                continue
            try:
                path = directory / Path(value).expanduser()
            except RuntimeError:
                ui.message("Cannot find that home directory")
                continue
        else:
            path = Path(option)
        if path.is_dir():
            directory = path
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
) -> None:
    name = row["profile"]
    current = config.get("key_name")
    key = None
    if kind == "key":
        key = choose_key(ui, request, change, current, online)
        if not key or key["name"] == current:
            return
        arguments = ["change-key", name, key["name"]]
    else:
        path = choose_file(ui)
        if path is None:
            return
        label = ui.input("New location label", value=one_line(path.stem)[:80])
        if label is None:
            return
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
                return
            arguments.append(f"--key={key['name']}")
        elif choice in {"current", "file"}:
            arguments.append("--keep-key" if choice == "current" else "--use-file-key")
        else:
            return
        report = request(*arguments, "--dry-run")
    if key and report["after"]["client_public_key"] != key["public_key"]:
        raise BusyError("The private key selection changed. Open the key list again.")
    if not report.get("changed"):
        ui.message("Configuration unchanged")
        return
    before, after = report["before"], report["after"]
    values = {
        "Location": f"{before['label'] or '—'} → {after['label'] or '—'}",
        "Endpoint": f"{before['endpoint']} → {after['endpoint']}",
        "Private key": f"{before['key_name']} → {after['key_name']}",
        "Current IP": row.get("public_ip"),
        "SOCKS5 port": row.get("proxy_port"),
    }
    action = "Apply & reconnect" if report["reconnect"] else "Apply"
    description = (
        "The previous configuration is restored on failure."
        if report["reconnect"]
        else ("The profile will stay offline.")
    )
    if ui.confirm(
        f"CHANGE {'LOCATION' if kind == 'location' else 'PRIVATE KEY'} · {name}",
        action,
        fields(values),
        description,
    ):
        confirmation = report["confirmation"]
        updated = change(*arguments, "--apply", f"--confirm={confirmation}")
        if updated.get("reconnect"):
            ui.message("Configuration saved", "Profile reconnected and verified.")
        else:
            ui.message("Configuration saved")


def edit_label(ui: Terminal, change: Request, row: Report) -> None:
    label = ui.input("Edit label  ·  Enter to save", value=row.get("label", ""))
    if label is not None and label != row.get("label", ""):
        change("menu-data", "profile", "label", row["profile"], "--", label)


def delete_profile(ui: Terminal, change: Request, row: Report) -> None:
    if ui.confirm(
        f"Delete {row['profile']}?",
        "Delete profile",
        fields({"Label": row.get("label"), "SOCKS5 port": row.get("proxy_port")}),
        "This permanently removes the profile. Saved keys are kept.",
    ):
        change("menu-data", "profile", "delete", row["profile"])


def report_error(ui: Terminal, error: VpnError) -> None:
    heading = {2: "Check input", 3: "Permission denied", 4: "VPN busy"}.get(
        error.exit_code, "Operation failed"
    )
    ui.message(heading, Text(one_line(error_text(str(error))), style="yellow"))
