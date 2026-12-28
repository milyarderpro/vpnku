"""Read-only diagnostics using the CLI's structured reports."""

from collections.abc import Callable

from rich.text import Text

from vpn_manager.errors import VpnError
from vpn_manager.menu_terminal import Request, Terminal, report_error
from vpn_manager.menu_views import dashboard_summary, event_lines, fields, profile_details, title
from vpn_manager.output import Report, _dns

DIAGNOSTICS = [
    ("health", "Check VPN health"),
    ("public", "Check public IP"),
    ("duplicate", "Check duplicate IPs"),
    ("dependencies", "Check dependencies"),
    ("proxy", "Proxy list"),
    ("logs", "View logs"),
    ("back", "Back"),
]
DUPLICATE_STATUS = {
    "no_active_profiles": "No active profiles",
    "duplicate": "Duplicate IPs found",
    "unverified": "Some IPs are unverified",
    "verified": "Active profiles have unique IPs",
}
ProfileInfo = Callable[[Report, Report | None], Report]


def diagnostics(
    ui: Terminal, request: Request, dashboard: Report, profile_info: ProfileInfo
) -> None:
    selected = ""
    snapshot = dashboard
    while True:
        summary = dashboard_summary(snapshot, ui.console.width) if snapshot else ""
        ui.draw(title("DIAGNOSTICS"), summary)
        action = ui.choose(DIAGNOSTICS, selected=selected)
        if action is None or action == "back":
            return
        selected = action
        try:
            if action == "health":
                report = request("check", "--duplicates", result_key="duplicate_check")
                snapshot = report
                _health(ui, report)
            elif action == "public":
                report = request("status", "--host-ip", result_key="host_ip_check")
                snapshot = report
                _public_ip(ui, report)
            elif action == "duplicate":
                report = request("check", "--duplicates", result_key="duplicate_check")
                snapshot = report
                _duplicates(ui, report)
            elif action == "dependencies":
                report = request("doctor", result_key="missing_packages")
                _dependencies(ui, report)
            elif action == "proxy":
                _proxies(ui, request("proxy", "list"))
            elif action == "logs":
                _logs(ui, request, dashboard, profile_info)
        except VpnError as error:
            report_error(ui, error)


def _health(ui: Terminal, report: Report) -> None:
    main = report.get("main_vpn")
    check = report["duplicate_check"]
    active = set(check["active_profiles"])
    ready = all(row.get("ready") for row in report["profiles"] if row["profile"] in active)
    protected = not main or (
        main["connection"] == "verified" and main["protection"] == "active" and _dns(main) == "OK"
    )
    if protected and ready and check["state"] == "verified":
        status = "All checks passed"
    elif not active and not main:
        status = "No active profiles"
    else:
        status = "Review VPN status"
    ui.result(
        "VPN HEALTH",
        fields({"Result": status, "Unique IPs": DUPLICATE_STATUS[check["state"]]}),
    )


def _public_ip(ui: Terminal, report: Report) -> None:
    main = report.get("main_vpn") or {}
    check = report["host_ip_check"]
    status = {"verified": "Verified", "mismatch": "Mismatch"}.get(check["state"], "Failed")
    notes = []
    if check["state"] == "not_checked":
        notes.append(
            "The host IP probe was skipped while VPN protection or the link was unverified."
        )
    ui.result(
        "PUBLIC IP",
        fields(
            {"Host IP": check["public_ip"], "Main VPN IP": main.get("public_ip"), "Result": status}
        ),
        *notes,
    )


def _duplicates(ui: Terminal, report: Report) -> None:
    summary = report["duplicate_check"]
    active = set(summary["active_profiles"])
    lines: list[object] = [DUPLICATE_STATUS[summary["state"]]]
    for row in report["profiles"]:
        if row["profile"] in active:
            note = f" · Same IP as {', '.join(row['duplicates'])}" if row["duplicates"] else ""
            lines.append(
                Text(
                    f"{row['profile']}  {row.get('public_ip') or 'Unverified'}{note}",
                    style="yellow" if note or not row.get("public_ip") else "",
                )
            )
    ui.result("DUPLICATE IPS", *lines)


def _dependencies(ui: Terminal, report: Report) -> None:
    missing = report["missing_packages"]
    dns = (report.get("dns") or "unknown").replace("_", " ").capitalize()
    actions = []
    if missing:
        actions.append("Install missing packages with sudo apt install " + " ".join(missing))
    if report["wireguard"] != "available":
        actions.append("Check WireGuard support in the Ubuntu kernel.")
    if report["network_namespace"] != "detected":
        actions.append("Use an Ubuntu host with network namespace support.")
    ui.result(
        "DEPENDENCIES",
        fields(
            {
                "Ubuntu": report["os"],
                "WireGuard": report["wireguard"].capitalize(),
                "Network namespaces": report["network_namespace"].capitalize(),
                "DNS": dns,
                "Docker": report["docker"].capitalize(),
                "Tailscale": report["tailscale"].capitalize(),
                "Missing packages": ", ".join(missing) or "None",
            }
        ),
        *actions,
    )


def _proxies(ui: Terminal, report: Report) -> None:
    lines = [
        fields(
            {
                "Profile": row["profile"],
                "SOCKS5": row["proxy"],
                "Service": (row["proxy_unit"] or "unknown").capitalize(),
            }
        )
        for row in report["profiles"]
    ]
    ui.result("PROXY LIST", *(lines or ["No SOCKS5 proxies configured"]))


def _logs(ui: Terminal, request: Request, dashboard: Report, profile_info: ProfileInfo) -> None:
    rows = {row["profile"]: row for row in dashboard.get("profiles", [])}
    selected = ""
    while True:
        ui.draw(title("SELECT PROFILE"), *(["No profiles"] if not rows else []))
        name = ui.choose(
            [*((name, name) for name in rows), (":back", "Back")],
            search=len(rows) > 10,
            search_id="logs",
            selected=selected,
        )
        if name is None or name == ":back":
            return
        selected = name
        main = dashboard.get("main_vpn")
        _profile_logs(
            ui,
            request,
            rows[name],
            main if main and main["profile"] == name else None,
            profile_info,
        )


def _profile_logs(
    ui: Terminal, request: Request, row: Report, main: Report | None, profile_info: ProfileInfo
) -> None:
    name = row["profile"]
    role = "main" if main else "profile"
    action = "refresh"
    while True:
        if action == "refresh":
            logs = request("menu-data", role, "logs", name)
        ui.draw(
            title(f"RECENT LOGS · {name}"), *event_lines(logs)[-max(1, ui.console.height - 9) :]
        )
        action = ui.choose(
            [("refresh", "Refresh"), ("details", "View details"), ("back", "Back")], selected=action
        )
        if action == "details":
            config = profile_info(row, main)
            ui.page(f"DETAILS · {name}", profile_details(row, config, main), *event_lines(logs))
        elif action != "refresh":
            return
