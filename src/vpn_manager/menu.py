"""Entry point and navigation for the optional interactive menu."""

from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from functools import partial
from typing import Any

from rich.text import Text

from vpn_manager import __version__
from vpn_manager.arguments import PROFILE_CHANGES, parse_arguments
from vpn_manager.errors import BusyError, InputError, PermissionError, VpnError
from vpn_manager.menu_access import public_access
from vpn_manager.menu_diagnostics import diagnostics
from vpn_manager.menu_exclude import exclusions
from vpn_manager.menu_import import import_profile
from vpn_manager.menu_keys import private_keys
from vpn_manager.menu_profile import (
    autostart,
    change_proxy,
    connection,
    delete_profile,
    edit_label,
    profile_actions,
    proxy_settings,
    reconnect_schedule,
    replacement,
    settings_choices,
    toggle_duplicate_ip,
)
from vpn_manager.menu_terminal import Terminal, report_error
from vpn_manager.menu_views import (
    dashboard_rows,
    dashboard_summary,
    event_lines,
    fields,
    profile_details,
    profile_summary,
    state,
    title,
)
from vpn_manager.messages import error_text
from vpn_manager.output import (
    Report,
    _dns,
    _reasons,
    duplicate_ip_fields,
    main_label,
    schedule_fields,
)
from vpn_manager.services.health import annotate_duplicates
from vpn_manager.services.profiles import PROFILE_NAME

ERRORS = {2: InputError, 3: PermissionError, 4: BusyError}
Route = Callable[[Any, list[str]], tuple[Report, int]]
Admin = Callable[[list[str], bytes | None], tuple[Report, int]]
ReadConfig = Callable[[str], bytes]
PROFILE_HEALTH_FIELDS = {
    "state",
    "proxy_port",
    "proxy_unit",
    "desired_up",
    "tunnel_link",
    "tunnel_unit",
    "is_connected",
    "public_ip",
}


def _progress_label(args: list[str]) -> str:
    """Only trusted action names and validated profile IDs belong on screen."""
    command = args[0]
    if command == "menu-data":
        command = args[1]
        if command in {"profile", "main"}:
            action = args[2]
            verb = {
                "info": "Loading",
                "inspect": "Checking",
                "logs": "Loading logs for",
                "up": "Connecting",
                "down": "Disconnecting",
                "recover": "Recovering",
                "restart": "Restarting",
            }.get(action)
            if verb and PROFILE_NAME.fullmatch(args[3]):
                return f"{verb} {args[3]}…"
            return "Updating profile…"
    if command == "status" and "--host-ip" in args:
        return "Checking public IP…"
    return {
        "status": "Checking VPN status…",
        "check": "Checking VPN health and IPs…",
        "doctor": "Checking dependencies…",
        "proxy": "Loading proxies…",
        "list": "Loading profiles…",
        "import-preview": "Checking configuration…",
        "import-save": "Importing profile…",
        "keys": "Loading private keys…",
        "key-manage": "Processing private key…",
        "key-preview": "Checking private key…",
        "confirm": "Saving settings…",
        "rollback": "Restoring settings…",
        "exclude": "Processing exclusions…",
        "main": "Checking main VPN…",
        "public-access": "Checking public access…",
        "access": "Processing public access…",
        "change-location": "Processing location…",
        "change-key": "Processing private key…",
    }.get(command, "Working…")


def _profile_observation(report: object, name: str) -> Report | None:
    if (
        isinstance(report, dict)
        and report.get("profile") == name
        and report.get("checked_at")
        and PROFILE_HEALTH_FIELDS <= report.keys()
    ):
        return report
    return None


def _same_profile_config(observation: Report, details: Report) -> bool:
    identity = details.get("health_config_id")
    return (
        isinstance(identity, str)
        and bool(identity)
        and observation.get("health_config_id") == identity
    )


class Menu:
    def __init__(self, ui: Terminal, route: Route, admin: Admin, read_config: ReadConfig) -> None:
        self.ui, self.route, self.admin = ui, route, admin
        self._read_config = read_config
        self.report: Report = {}
        self.checked = ""
        self.dirty = False
        self.version = f"v{__version__}"
        self.error = ""

    def read_config(self, path: str) -> bytes:
        with self.ui.progress("Reading configuration…"):
            return self._read_config(path)

    def request(
        self,
        *arguments: str,
        data: bytes | None = None,
        result_key: str | None = None,
        profile_role: str = "profile",
    ) -> Report:
        args = list(arguments)
        with self.ui.progress(_progress_label(args)):
            if args[0] == "menu-data" or data is not None:
                report, code = self.admin(args, data)
            else:
                options = parse_arguments(args)
                if options.command in PROFILE_CHANGES:
                    options.menu_role = profile_role
                elif options.command == "exclude":
                    options.menu_role = "exclude"
                elif options.command in {"status", "check", "list"} or args == ["proxy", "list"]:
                    options.menu_role = "report"
                report, code = self.route(options, args)
        if code == 1 and result_key is not None and result_key in report:
            return report
        if code and not (
            report.get("requires_key_choice") or report.get("preview_state") == "blocked"
        ):
            if report.get("main_vpn"):
                raise VpnError("Main VPN connection could not be verified. Check details and logs.")
            raise ERRORS.get(code, VpnError)(report.get("message", "Check status and logs."))
        return report

    def change(self, *arguments: str, data: bytes | None = None) -> Report:
        self.dirty = True
        return self.request(*arguments, data=data)

    def _change_profile(self, row: Report, details: Report, *arguments: str) -> Report:
        action = arguments[2] if arguments[0] == "menu-data" else arguments[0]
        metadata_only = action in {"label", "autostart", "schedule"}
        try:
            result = self.request(*arguments)
        except VpnError:
            # A failed operation may have changed configuration or stopped a service.
            with suppress(VpnError):
                self._update_profile(row, details, inspect=not metadata_only)
            raise

        measured = None if metadata_only else _profile_observation(result, row["profile"])
        try:
            self._update_profile(
                row, details, measured=measured, inspect=not metadata_only and measured is None
            )
        except VpnError as error:
            raise type(error)(
                f"The change completed, but profile status could not be verified. {error}"
            ) from None
        if (
            action == "proxy"
            and arguments[3] == "add"
            and (not result.get("proxy_port") or row.get("proxy_port") != result["proxy_port"])
        ):
            raise VpnError("SOCKS5 port could not be verified. Check the current profile.")
        return result if action in PROFILE_CHANGES else row

    def _update_profile(
        self, row: Report, details: Report, *, measured: Report | None = None, inspect: bool = False
    ) -> None:
        name = row["profile"]
        try:
            if not inspect and not row.get("menu_unverified"):
                current = self.request("menu-data", "profile", "info", name)
                displayed = measured if measured is not None else row
                inspect = not _same_profile_config(displayed, current)
            else:
                inspect = True
            if inspect:
                current = self.request("menu-data", "profile", "inspect", name)
                measured = _profile_observation(current.pop("health", None), name)
                if measured is None or not _same_profile_config(measured, current):
                    raise VpnError("Profile status could not be verified. Refresh the dashboard.")
        except VpnError:
            row.pop("health_config_id", None)
            row.update(
                state="unverified",
                menu_unverified=True,
                ready=False,
                is_connected=False,
                public_ip=None,
                tunnel_public_ip=None,
                proxy_public_ip=None,
                proxy=None,
                proxy_unit=None,
                proxy_listening=False,
                tunnel_unit=None,
                tunnel_link=None,
                route_protected=False,
                dns_check="unknown",
                proxy_dns_check="unknown",
                last_handshake=None,
                checked_at=None,
                verified_at=None,
                reasons=["profile_status_unverified"],
            )
            details.clear()
            self._compare_profile_ips()
            raise

        if measured is not None:
            row.clear()
            row.update(measured)
            self._compare_profile_ips()
        row["label"] = current["label"]
        details.clear()
        details.update(current)
        gate = row.get("auto_resolve_duplicate_ip")
        if gate and gate["enabled"] == current.get("auto_resolve_duplicate_ip", {}).get("enabled"):
            # The health observation also accounts for a held or unavailable proxy.
            details["auto_resolve_duplicate_ip"] = gate

    def _compare_profile_ips(self) -> None:
        rows = self.report["profiles"]
        annotate_duplicates(rows)
        if any(row.get("menu_unverified") for row in rows):
            for row in rows:
                if row["uniqueness"] == "verified":
                    row["uniqueness"] = "unknown"

    def _profile_info(self, row: Report, main: Report | None) -> Report:
        if main:
            return self.request("menu-data", "main", "info", row["profile"])
        details: Report = {}
        self._update_profile(row, details)
        return details

    def online_profiles(self) -> set[str]:
        return {
            row["profile"]
            for row in self.report.get("profiles", [])
            if row.get("is_connected", row["state"] == "healthy")
        }

    def update(self) -> None:
        self.dirty = False
        try:
            report = self.request("status")
            main = report.get("main_vpn")
            report["public_access"] = (
                main["public_access"]
                if main
                else self.request("public-access", "show")["public_access"]
            )
        except VpnError as error:
            self.report = {}
            self.error = error_text(str(error))
            if error.exit_code == 3:
                raise
        else:
            self.report = report
            self.checked = datetime.now().strftime("%H:%M")
            self.error = ""

    def run(self) -> int:
        self.update()
        selected = ""
        while True:
            options = []
            rows = []
            header = ""
            lines: list[object] = [title(f"VPN MANAGER {self.version}")]
            if self.report:
                lines[0] = title(f"VPN MANAGER {self.version}   ·   Full check {self.checked}")
                if self.ui.console.height < 17:
                    lines[0] = title(f"VPN MANAGER {self.version} · {self.checked}")
                    online = sum(item["state"] == "healthy" for item in self.report["profiles"])
                    lines.append(f"Profiles  {online}/{len(self.report['profiles'])} online")
                else:
                    lines.append(dashboard_summary(self.report, self.ui.console.width))
                if self.report.get("main_vpn"):
                    lines.append(
                        Text(f"Public Access  {self.report['public_access'].capitalize()}")
                    )
                header, rows = dashboard_rows(self.report, self.ui.console.width)
                if not rows:
                    lines.append("No profiles")
                    header = ""
                options.extend(rows)
                if not self.report.get("main_vpn"):
                    if any(
                        not row.get("proxy_port") and not row.get("replacement_pending")
                        for row in self.report["profiles"]
                    ):
                        options.append((":preview", "Preview Main VPN"))
                    options.append(
                        (":access", f"Public Access  {self.report['public_access'].capitalize()}")
                    )
                options.extend(
                    [
                        (":import", "Import profile"),
                        (":keys", "Private keys"),
                        (":exclude", "Exclude"),
                        (":diagnostics", "Diagnostics"),
                    ]
                )
            elif self.error:
                lines.append(Text(self.error, style="yellow"))
            self.ui.draw(*lines)
            target = self.ui.choose(
                [*options, (":refresh", "Refresh"), (":exit", "Exit")],
                selected=selected,
                search=len(rows) > min(8, self.ui.console.height // 2),
                search_id="profiles",
                hint="Esc Exit",
                header=header,
            )
            if target is None or target == ":exit":
                return 0
            selected = target
            if target == ":refresh":
                self.update()
                continue
            try:
                if target == ":preview":
                    self.preview_main()
                elif target == ":access":
                    public_access(self.ui, self.request, self.change)
                elif target == ":import":
                    imported = import_profile(
                        self.ui, self.request, self.change, self.read_config, self.online_profiles()
                    )
                    selected = imported or target
                elif target == ":keys":
                    private_keys(self.ui, self.request, self.online_profiles())
                elif target == ":exclude":
                    exclusions(self.ui, self.request, self.change)
                elif target == ":diagnostics":
                    diagnostics(self.ui, self.request, self.report, self._profile_info)
                else:
                    self.open_profile(target)
                    if self.report and target not in {
                        item["profile"] for item in self.report["profiles"]
                    }:
                        names = [key for key, _ in rows]
                        index = names.index(target)
                        names.pop(index)
                        selected = names[min(index, len(names) - 1)] if names else ":import"
            except VpnError as error:
                report_error(self.ui, error)
            if self.dirty:
                self.update()

    def preview_main(self) -> None:
        rows = [
            row
            for row in self.report["profiles"]
            if not row.get("proxy_port") and not row.get("replacement_pending")
        ]
        self.ui.draw(title("PREVIEW MAIN VPN"))
        name = self.ui.choose([(row["profile"], row["profile"]) for row in rows] + [("", "Back")])
        if name:
            result = self.request("main", name, "--dry-run")
            impact = {
                key.replace("_", " ").capitalize(): value for key, value in result["impact"].items()
            }
            impact["Kill Switch"] = result["kill_switch"].capitalize()
            reasons = [
                Text(error_text(item["message"]), style="yellow") for item in result["reasons"]
            ]
            self.ui.page(
                f"MAIN VPN PREVIEW · {name}",
                fields(impact),
                *reasons,
                result["warning"],
                f"See the CLI guide before running vpn main {name} --apply.",
            )

    def open_profile(self, name: str) -> None:
        selected = ""
        notice = None
        while row := next(
            (item for item in self.report.get("profiles", []) if item["profile"] == name), None
        ):
            main = self.report.get("main_vpn")
            main = main if main and main["profile"] == name else None
            config = self._profile_info(row, main)
            while not self.dirty:
                action = self.profile_choice(row, config, main, selected, notice)
                if not action or action == "back":
                    return
                selected = "details" if action in {"up", "down", "restart", "recover"} else action
                notice = None
                try:
                    notice = self.profile_action(action, row, config, main)
                except VpnError as error:
                    report_error(self.ui, error)
            self.update()

    def profile_choice(
        self, row: Report, config: Report, main: Report | None, selected: str, notice: str | None
    ) -> str | None:
        if row.get("menu_unverified"):
            self.ui.draw(
                title(f"{row['profile']}  ·  Unverified"),
                "Refresh the dashboard to verify this profile.",
            )
            return self.ui.choose([("back", "Back")])
        name = f"MAIN VPN · {row['profile']}" if main else row["profile"]
        if config.get("label"):
            name += f" · {config['label']}"
        label = main_label(main).plain if main else state(row["state"]).plain
        extra = []
        if main:
            actions = []
            if not main["link_up"]:
                actions.append(("up", "Connect"))
            if main["link_up"] or main.get("desired_up") or main["protection"] == "active":
                actions.append(("down", "Disconnect · use original IP"))
            if main["link_up"]:
                actions.append(("restart", "Restart"))
            if main["protection"] == "default":
                extra.append("Default network")
            if main["connection"] == "down" and main["protection"] == "active":
                extra.append(Text("Internet blocked by the kill switch.", style="yellow"))
        else:
            actions = profile_actions(row)
            if row.get("replacement_pending"):
                extra.append(Text("Configuration recovery pending.", style="yellow"))
        choices = [("details", f"Status        {label}")]
        choices.extend(item for item in actions if item[0] != "delete")
        if not row.get("replacement_pending"):
            settings = settings_choices(row, config, main)
            choices.extend(settings)
            if selected.startswith("proxy"):
                selected = next((key for key, _ in settings if key.startswith("proxy")), "details")
            if (
                not main
                and row["state"] in {"checking", "resolving", "blocked"}
                and (reason := _reasons(row))
            ):
                extra.append(Text(reason, style="yellow"))
        choices.append(("logs", "Logs"))
        choices.extend(item for item in actions if item[0] == "delete")
        if notice:
            extra.append(Text(notice, style="green"))
        source = main or row
        summary = f"IP  {source.get('public_ip') or '—'}   DNS  {_dns(source)}"
        if row.get("proxy") and self.ui.console.height >= 18:
            summary += f"   {row['proxy']}"
        heading = title(f"{name}  ·  {label}")
        heading.truncate(self.ui.console.width, overflow="ellipsis")
        self.ui.draw(heading, Text(summary), *extra)
        return self.ui.choose([*choices, ("back", "Back")], selected=selected or "details")

    def profile_action(
        self, action: str, row: Report, config: Report, main: Report | None
    ) -> str | None:
        name = row["profile"]
        role = "main" if main else "profile"
        change = self.change if main else partial(self._change_profile, row, config)
        if action in {"up", "down", "restart", "recover"}:
            return connection(self.ui, change, row, main, action)
        elif action == "details":
            self.ui.page(
                f"DETAILS · {name}",
                profile_summary(row, config, main),
                profile_details(row, config, main),
                fields(schedule_fields(config)),
                *([fields(duplicate_ip_fields(config))] if not main else []),
            )
        elif action == "logs":
            logs = self.request("menu-data", role, "logs", name)
            self.ui.page(f"RECENT LOGS · {name}", *event_lines(logs))
        elif action == "access":
            public_access(self.ui, self.request, self.change)
        elif action == "kill-switch" and main:
            enabled = main.get("kill_switch") != "off"
            label = "Turn Off" if enabled else "Turn On"
            warning = (
                "Your original public IP will be used if the VPN goes down."
                if enabled
                else "Internet is blocked if the VPN fails."
            )
            if self.ui.confirm(
                "KILL SWITCH", label, fields({"Current": "On" if enabled else "Off"}), warning
            ):
                args = ("off", "--allow-direct") if enabled else ("on",)
                change("menu-data", "main", "kill-switch", name, *args)
                return f"Kill Switch {'Off' if enabled else 'On'}"
        elif action == "autostart":
            return autostart(self.ui, change, name, role, config)
        elif action == "schedule":
            return reconnect_schedule(self.ui, change, name, role, config)
        elif action == "duplicate-ip":
            return toggle_duplicate_ip(self.ui, change, name, config)
        elif action in {"proxy-start", "proxy-stop"}:
            return change_proxy(self.ui, change, name, action.removeprefix("proxy-"))
        elif action == "proxy":
            ports = {
                item["proxy_port"] for item in self.report["profiles"] if item.get("proxy_port")
            }
            return proxy_settings(self.ui, change, row, ports)
        elif action == "delete":
            delete_profile(self.ui, self.change, row)
        elif action == "label":
            return edit_label(self.ui, change, row)
        elif action in {"location", "key"}:
            request = partial(self.request, profile_role=role) if main else self.request

            def apply(*arguments: str) -> Report:
                self.dirty = True
                return request(*arguments)

            return replacement(
                self.ui,
                request,
                apply if main else change,
                row,
                config,
                action,
                self.online_profiles(),
            )
        return None


def run_menu(route: Route, admin: Admin, read_config: ReadConfig, *, no_color: bool) -> int:
    ui = Terminal.open(no_color=no_color)
    with ui.screen():
        try:
            return Menu(ui, route, admin, read_config).run()
        except (KeyboardInterrupt, EOFError):
            return 0
