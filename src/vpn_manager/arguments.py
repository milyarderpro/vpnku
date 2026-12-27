import argparse

from vpn_manager.config import PUBLIC_ACCESS_MODES
from vpn_manager.errors import InputError
from vpn_manager.services.duplicate_ip import WARNING as DUPLICATE_IP_WARNING
from vpn_manager.services.schedule import WARNING as SCHEDULE_WARNING

PROFILE_COMMANDS = {
    "info": "Show profile details",
    "delete": "Delete a profile",
    "up": "Connect",
    "down": "Disconnect (the main VPN returns to the original IP)",
    "restart": "Reconnect",
    "logs": "Show recent events",
    "label": "Rename a label",
}


SESSION_KEYS = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_SESSION_TYPE")
SESSION_LIMIT = 4096
APP_REQUEST_LIMIT = 32 * 1024

DISPLAY_FLAGS = {"--verbose", "--no-color"}
PROFILE_CHANGES = {"change-location", "change-key"}


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise InputError("Perintah atau pilihan tidak valid. Lihat vpn --help.")


def parser() -> ArgumentParser:
    main = ArgumentParser(
        prog="vpn",
        description="VPN Manager · WireGuard and SOCKS5",
        epilog="Installed CLI: vpn update | vpn uninstall (keeps profiles)",
    )
    main.add_argument("--json", action="store_true", help="Print JSON")
    main.add_argument("--verbose", action="store_true", help="Show details")
    main.add_argument("--no-color", action="store_true", help="Disable colors")
    main.add_argument("--version", action="store_true", help="Show the VPN Manager version")
    commands = main.add_subparsers(dest="command", metavar="COMMAND")
    commands.add_parser("menu", help="Open the interactive menu (requires Gum)")
    commands.add_parser("doctor", help="Check system requirements")
    commands.add_parser("list", help="List profiles")
    status = commands.add_parser("status", help="Check connection health")
    status.add_argument(
        "--host-ip",
        action="store_true",
        help="Check host IPv4 via api.ipify.org",
    )
    preview = commands.add_parser(
        "main", help="Preview or activate the main VPN", allow_abbrev=False
    )
    preview.add_argument("profile")
    mode = preview.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Preview without applying changes")
    mode.add_argument("--apply", action="store_true", help="Activate with automatic rollback")
    public_access = commands.add_parser("public-access", help="Manage the Public Access mode")
    access_actions = public_access.add_subparsers(dest="public_access_action", required=True)
    access_actions.add_parser("show", help="Show the current or saved mode")
    set_mode = access_actions.add_parser(
        "set", help="Change the Public Access mode", allow_abbrev=False
    )
    set_mode.add_argument("mode", choices=PUBLIC_ACCESS_MODES)
    access_change = set_mode.add_mutually_exclusive_group(required=True)
    access_change.add_argument("--dry-run", action="store_true", help="Preview without changes")
    access_change.add_argument("--apply", action="store_true", help="Apply with automatic rollback")
    public_admin = commands.add_parser(
        "public-admin", help="Allow bounded public SSH or XRDP replies"
    )
    public_actions = public_admin.add_subparsers(dest="public_admin_action", required=True)
    public_actions.add_parser("list", help="Show both services and their saved grants")
    for action in ("enable", "disable"):
        service = public_actions.add_parser(action, allow_abbrev=False)
        service.add_argument("service", choices=("ssh", "xrdp"))
        if action == "enable":
            service.add_argument("--interface", required=True, help="Physical IPv4 uplink")
            service.add_argument("--local", required=True, help="Private IPv4 on the uplink")
            service.add_argument("--port", type=int, required=True, help="Local TCP listener port")
            service.add_argument(
                "--source",
                action="append",
                required=True,
                help="Approved remote IPv4 or CIDR; repeat for more sources",
            )
        service_mode = service.add_mutually_exclusive_group(required=True)
        service_mode.add_argument("--dry-run", action="store_true", help="Preview without changes")
        service_mode.add_argument(
            "--apply", action="store_true", help="Apply with automatic rollback"
        )
    for name, help_text in PROFILE_COMMANDS.items():
        command = commands.add_parser(name, help=help_text)
        command.add_argument("profile")
        if name == "label":
            command.add_argument("label")
    autostart = commands.add_parser("autostart", help="Manage automatic boot connections")
    autostart.add_argument("profile")
    autostart.add_argument("setting", choices=("on", "off", "status"))
    reconnect_schedule = commands.add_parser(
        "schedule", help="Set or show a profile's scheduled reconnect", epilog=SCHEDULE_WARNING
    )
    reconnect_schedule.add_argument("profile")
    reconnect_schedule.add_argument(
        "setting",
        nargs="?",
        default="status",
        metavar="status|off|INTERVAL",
        help="Use minutes (30m) or hours (6h)",
    )
    duplicate_ip = commands.add_parser(
        "auto-resolve-duplicate-ip",
        help="Set or show duplicate IP resolution for an additional profile",
        epilog=DUPLICATE_IP_WARNING,
        allow_abbrev=False,
    )
    duplicate_ip.add_argument("profile")
    duplicate_ip.add_argument(
        "setting", choices=("on", "off", "status"), nargs="?", default="status"
    )
    duplicate_ip.add_argument("--apply", action="store_true", help="Accept the warning and turn On")
    kill_switch = commands.add_parser("kill-switch", help="Manage main VPN failure protection")
    kill_switch.add_argument("profile")
    kill_switch.add_argument("setting", choices=("on", "off", "status"))
    kill_switch.add_argument(
        "--allow-direct", action="store_true", help="Allow the original public IP if the VPN fails"
    )
    import_config = commands.add_parser(
        "import", help="Import a WireGuard file", allow_abbrev=False
    )
    import_config.add_argument("file")
    import_config.add_argument("profile")
    import_config.add_argument("--label", default="")
    import_config.add_argument("--port")
    key_source = import_config.add_mutually_exclusive_group()
    key_source.add_argument(
        "--key", action="append", metavar="NAME", help="Use a saved key if the file has none"
    )
    key_source.add_argument(
        "--new-key", action="append", metavar="NAME", help="Enter a new key if the file has none"
    )
    keys = commands.add_parser("keys", help="Manage saved WireGuard private keys")
    key_actions = keys.add_subparsers(dest="key_action", required=True)
    key_actions.add_parser("list", help="List keys and their profile references")
    for action, help_text in (
        ("add", "Save a key from hidden input"),
        ("info", "Show a key and its references"),
        ("rename", "Rename a saved key"),
        ("delete", "Delete an unused key"),
    ):
        command = key_actions.add_parser(action, help=help_text)
        command.add_argument("name")
        if action == "rename":
            command.add_argument("new_name")
    replace_config = commands.add_parser("replace", help="Replace a configuration")
    replace_config.add_argument("profile")
    replace_config.add_argument("file")
    location = commands.add_parser(
        "change-location", help="Change a profile's server", allow_abbrev=False
    )
    location.add_argument("profile")
    location.add_argument("file")
    location.add_argument("--label", help="Update the profile label")
    location_key = location.add_mutually_exclusive_group()
    location_key.add_argument(
        "--keep-key",
        dest="key_source",
        action="store_const",
        const="current",
        help="Keep the profile's current private key",
    )
    location_key.add_argument(
        "--use-file-key",
        dest="key_source",
        action="store_const",
        const="file",
        help="Use the private key in the new file",
    )
    location_key.add_argument("--key", metavar="NAME", help="Use a saved private key")
    change_key = commands.add_parser(
        "change-key", help="Assign a saved key to a profile", allow_abbrev=False
    )
    change_key.add_argument("profile")
    change_key.add_argument("key", metavar="KEY")
    for command in (location, change_key):
        mode = command.add_mutually_exclusive_group(required=True)
        mode.add_argument("--dry-run", action="store_true", help="Preview without changes")
        mode.add_argument("--apply", action="store_true", help="Apply with rollback on failure")
        command.add_argument(
            "--confirm", metavar="TOKEN", help="Confirm an online change from a preview"
        )
    for action, text in (("ip", "Show public IP"), ("ready", "Check readiness")):
        check_profile = commands.add_parser(action, help=text)
        check_profile.add_argument("profile")
        if action == "ready":
            check_profile.add_argument("--unique", action="store_true")
    check = commands.add_parser("check", help="Check for duplicate IPs")
    check.add_argument("--duplicates", action="store_true")
    proxy = commands.add_parser("proxy", help="Manage SOCKS5 proxies")
    proxy_commands = proxy.add_subparsers(dest="proxy_action", required=True)
    proxy_commands.add_parser("list")
    for action in ("add", "start", "stop"):
        proxy_command = proxy_commands.add_parser(action)
        proxy_command.add_argument("profile")
        if action == "add":
            proxy_command.add_argument("port")
    exclude = commands.add_parser("exclude", help="Manage Direct rules (uses your real IP)")
    actions = exclude.add_subparsers(dest="exclude_action", required=True)
    add = actions.add_parser("add", help="Allow Direct traffic")
    add.add_argument("kind", choices=("app", "ip", "subnet"))
    add.add_argument("target")
    actions.add_parser("list", help="Show saved rules")
    actions.add_parser("apps", help="Find installed desktop apps")
    actions.add_parser("open", help="Open a managed desktop entry").add_argument("target")
    for action in ("enable", "disable", "remove", "launch"):
        actions.add_parser(action, help=f"{action.capitalize()} by rule ID").add_argument("id")
    run = commands.add_parser("run", help="Start an isolated app using your real IP")
    run.add_argument("path", choices=("direct",))
    run.add_argument("target")
    confirm = commands.add_parser("confirm", help="Confirm a pending recovery transaction")
    confirm.add_argument("id")
    rollback = commands.add_parser("rollback", help="Restore a pending transaction")
    rollback.add_argument("id")
    recovery = commands.add_parser("recovery", help="Test or run local recovery")
    recovery_commands = recovery.add_subparsers(dest="recovery_action", required=True)
    test = recovery_commands.add_parser("test", help="Toggle an app-owned test marker")
    test.add_argument("--dry-run", action="store_true", help="Preview the test change")
    warning = "Emergency recovery may restore the original public IP."
    recovery_commands.add_parser("emergency", help=warning, description=warning)
    release = recovery_commands.add_parser(
        "release",
        help="Release confirmed main VPN protection",
        description=warning,
        allow_abbrev=False,
    )
    release.add_argument("--allow-direct", action="store_true", help=warning)
    return main


def parse_arguments(arguments: list[str]) -> argparse.Namespace:
    flags = DISPLAY_FLAGS | {"--json"}
    options = parser().parse_args([arg for arg in arguments if arg not in flags])
    if options.command == "import":
        source = options.key or options.new_key or []
        if len(source) > 1:
            raise InputError("Choose only one source for the WireGuard private key.")
        options.key = options.key[0] if options.key else None
        options.new_key = options.new_key[0] if options.new_key else None
    if options.command == "main" and not (options.dry_run or options.apply):
        raise InputError("Use vpn main PROFILE --dry-run or --apply.")
    if options.command == "kill-switch" and options.setting == "off" and not options.allow_direct:
        raise InputError("The original public IP may be used if the VPN fails. Use --allow-direct.")
    if options.command == "auto-resolve-duplicate-ip":
        if options.setting == "on" and not options.apply:
            raise InputError(f"{DUPLICATE_IP_WARNING} Use on --apply to turn it On.")
        if options.apply and options.setting != "on":
            raise InputError("Use --apply only when turning Auto Resolve Duplicate IP On.")
    if (
        options.command in PROFILE_CHANGES
        and options.confirm is not None
        and (
            not options.apply
            or len(options.confirm) != 16
            or any(char not in "0123456789abcdef" for char in options.confirm)
        )
    ):
        raise InputError("Use --confirm TOKEN from the preview with --apply.")
    if (
        options.command == "recovery"
        and options.recovery_action == "release"
        and not options.allow_direct
    ):
        raise InputError("Releasing protection may expose your public IP. Use --allow-direct.")
    options.json = "--json" in arguments
    options.verbose = "--verbose" in arguments
    options.no_color = "--no-color" in arguments
    return options
