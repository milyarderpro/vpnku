"""Terminal presentation only. JSON stays independent of Rich."""

import os
import sys
from datetime import datetime
from typing import Any

from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from vpn_manager.arguments import PROFILE_CHANGES
from vpn_manager.messages import EVENTS, error_text
from vpn_manager.services.health import main_state
from vpn_manager.services.schedule import describe as describe_schedule

Report = dict[str, Any]
EMPTY = "—"
STATES = {
    "healthy": ("Online", "green"),
    "active": ("Active", "green"),
    "inactive": ("Offline", "dim"),
    "blocked": ("Blocked", "red"),
    "failed": ("Failed", "red"),
    "connecting": ("Connecting", "yellow"),
    "degraded": ("Degraded", "yellow"),
    "pending": ("Recovery", "yellow"),
}


def _state(row: Report, field: str) -> Text:
    key = "pending" if row.get("replacement_pending") else row.get(field) or "unknown"
    if key == "unknown" and "main_vpn_unknown" in row.get("reasons", []):
        return Text("Unverified", style="yellow")
    label, style = STATES.get(key, (key.capitalize(), "yellow"))
    return Text(label, style=style)


def _dns(row: Report) -> str:
    checks = [row.get("dns_check")]
    if row.get("proxy_port"):
        checks.append(row.get("proxy_dns_check"))
    if "failed" in checks:
        return "Fail"
    return "OK" if all(value == "passed" for value in checks) else EMPTY


def _time(value: str | float | None) -> str:
    if not value:
        return EMPTY
    dt = datetime.fromisoformat(value) if isinstance(value, str) else datetime.fromtimestamp(value)
    return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _fields(console: Console, values: Report, *, width: int = 13) -> None:
    for key, value in values.items():
        if isinstance(value, bool):
            value = "Yes" if value else "No"
        elif value is None or value == "":
            value = EMPTY
        console.print(Text.assemble((f"{key:<{width - 1}} ", "dim"), str(value)))


def _details(console: Console, row: Report) -> None:
    console.print(
        Text.assemble(
            (row["profile"], "bold"), "  ", _state(row, "state"), "  ", row.get("label", "")
        )
    )
    _fields(
        console,
        {
            "Public IP": row.get("public_ip"),
            "SOCKS5": row.get("proxy"),
            "Tunnel": row.get("tunnel_unit"),
            "Link": row.get("tunnel_link"),
            "Proxy": row.get("proxy_unit"),
            "Listening": row.get("proxy_listening"),
            "Tunnel IP": row.get("tunnel_public_ip"),
            "Proxy IP": row.get("proxy_public_ip"),
            "Tunnel DNS": row.get("dns_check"),
            "Proxy DNS": row.get("proxy_dns_check"),
            "Protected": row.get("route_protected"),
            "Unique IP": row.get("uniqueness"),
            "Duplicates": ", ".join(row.get("duplicates", [])),
            "Handshake": _time(row.get("last_handshake")),
            "Checked": _time(row.get("checked_at")),
            "Ready": row.get("ready"),
            "Reason": _reasons(row),
        },
    )
    if row.get("auto_resolve_duplicate_ip"):
        _fields(console, duplicate_ip_fields(row), width=26)


def _reasons(row: Report) -> str:
    return ", ".join(reason.replace("_", " ") for reason in row.get("reasons", []))


def _profiles(console: Console, action: str, payload: Report, verbose: bool) -> None:
    rows = payload["profiles"]
    if action == "status":
        host = payload["host_ip_check"]
        ip = host.get("public_ip") or (
            "Check failed" if host["state"] == "failed" else "Not checked"
        )
        if host["state"] == "mismatch":
            ip += " (VPN mismatch)"
        elif host["state"] == "failed" and host.get("public_ip"):
            ip += " (VPN IP unverified)"
        main = payload.get("main_vpn")
        mode = "Main VPN" if main and main["protection"] != "default" else "Default network"
        prefix = f"Host  {mode}  ·  IPv4" if console.width >= 48 else "Host IPv4"
        console.print(f"{prefix}  {ip}")
        if main:
            _main_status(console, main)
        if verbose:
            _fields(
                console,
                {
                    "Host route": payload["host_network_status"],
                    "IP checked": _time(host.get("checked_at")),
                },
            )
    if not rows:
        console.print("No proxies" if action == "proxy-list" else "No profiles")
        return
    if action == "check" and not verbose:
        summary = payload["duplicate_check"]
        if summary["state"] == "verified":
            console.print("✓ All active IPs are unique", style="green")
        elif summary["state"] == "no_active_profiles":
            console.print("No active profiles")
        for row in rows:
            if row["profile"] in summary["duplicate_profiles"]:
                console.print(f"! {row['profile']}  {row['public_ip']}  Duplicate", style="yellow")
        if summary["unverified_profiles"]:
            console.print("! Unverified  " + ", ".join(summary["unverified_profiles"]), style="red")
        return
    if verbose and action in {"status", "check"}:
        for row in rows:
            console.print()
            _details(console, row)
        return
    unit = {"list": "tunnel_unit", "proxy-list": "proxy_unit"}.get(action, "state")
    columns = {
        "list": ["Profile", "Label", "Port", "Tunnel"],
        "proxy-list": ["Profile", "SOCKS5", "Service"],
        "status": ["Profile", "Label", "Status", "Public IP", "Port", "DNS"],
    }[action]
    if console.width < 68 and action == "status":
        columns.remove("Label")
    table = Table(
        box=box.SIMPLE_HEAD, show_edge=False, padding=(0, 1), pad_edge=False, header_style="bold"
    )
    for col in columns:
        table.add_column(
            col.upper(),
            no_wrap=True,
            max_width=min(24, console.width - (58 if action == "status" else 34))
            if col == "Label"
            else None,
        )
    narrow = console.width < (44 if action == "list" else 56)
    for row in rows:
        values = {
            "Profile": row["profile"],
            "Label": row.get("label") or EMPTY,
            "Port": str(row.get("proxy_port") or EMPTY),
            "SOCKS5": row.get("proxy") or EMPTY,
            "Public IP": row.get("public_ip") or EMPTY,
            "DNS": _dns(row),
        }
        state = _state(row, unit)
        if narrow:
            console.print(Text.assemble(row["profile"], "  ", state))
            if action == "proxy-list":
                console.print(values["SOCKS5"])
            elif action == "status":
                console.print(f"{values['Public IP']}  :{values['Port']}  DNS {values['DNS']}")
            else:
                console.print(f"{values['Label']}  :{values['Port']}")
        else:
            table.add_row(*(values.get(col, state) for col in columns))
    if not narrow:
        console.print(table)
    if action == "status":
        online = sum(row["state"] == "healthy" for row in rows)
        summary = f"{online}/{len(rows)} online"
        if all(row.get("uniqueness") in {"verified", "not_applicable"} for row in rows) and online:
            summary += "  ·  No duplicates"
        console.print(summary, style="dim")
        for row in rows:
            resolution = row.get("auto_resolve_duplicate_ip", {})
            if resolution.get("status") in {"checking", "resolving", "blocked"}:
                fields = duplicate_ip_fields(row)
                details = "  ·  ".join(str(value) for value in list(fields.values())[1:] if value)
                console.print(f"! {row['profile']}  {details}", style="yellow")
                continue
            if row.get("duplicates"):
                console.print(
                    f"! {row['profile']} shares IP with " + ", ".join(row["duplicates"]),
                    style="yellow",
                )
            elif row["state"] not in {"healthy", "inactive"}:
                console.print(f"! {row['profile']}  {_reasons(row)}", style="yellow")


def _logs(console: Console, payload: Report, verbose: bool) -> None:
    entries = payload["entries"]
    if not entries:
        console.print("No events")
    for stamp, source, message in entries if verbose else entries[-12:]:
        level, detail = EVENTS.get(message, ("WARN", "Unknown event"))
        color = {"INFO": "cyan", "WARN": "yellow", "ERROR": "red"}[level]
        when = _time(stamp / 1_000_000 if stamp else None)
        console.print(
            Text.assemble(
                (when, "dim"),
                (f"  {level:<5}", color),
                f"  {payload['profile']}  ",
                (f"{source:<6}  ", "dim"),
                detail,
            )
        )


def _doctor(console: Console, row: Report, verbose: bool) -> None:
    gum = row["gum"]
    gum_status = {"failed": "check failed"}.get(gum["status"], gum["status"])
    if gum["version"]:
        gum_status += f" ({gum['version']})"
    _fields(
        console,
        {
            "OS": row["os"],
            "WireGuard": row["wireguard"],
            "Gum": gum_status,
            "Namespaces": row["network_namespace"],
            "DNS": row["dns"].replace("_", " "),
            "Docker": row["docker"],
            "Tailscale": row["tailscale"],
        },
    )
    if gum["hint"]:
        console.print(gum["hint"], style="yellow")
    if row["wireguard"] == "unknown":
        console.print("Check WireGuard kernel support", style="yellow")
    if row["network_namespace"] == "unknown":
        console.print("Check network namespace support", style="yellow")
    if row["missing_packages"]:
        console.print("Install  sudo apt install " + " ".join(row["missing_packages"]), style="red")
    if verbose:
        for family in ("ipv4", "ipv6"):
            stats = row[family]
            _fields(
                console,
                {
                    family.upper(): None
                    if not stats
                    else f"{stats['routes']} routes, {stats['default_routes']} default"
                },
            )
        _fields(
            console,
            {
                "Firewall": row["firewall_tables"],
                **row["admin_services"],
                "Admin ports": ", ".join(map(str, row["admin_ports"] or [])),
                "Used ports": ", ".join(map(str, row["occupied_ports"] or [])),
            },
        )
        if row["firewall_tables"] is None:
            console.print("Firewall details  sudo vpn doctor --verbose")


def _recovery(console: Console, payload: Report) -> None:
    if warning := payload.get("warning"):
        console.print(warning, style="yellow")
    transaction_state = payload["transaction_state"]
    if transaction_state in {"preview", "pending"}:
        change = payload["changes"]["test_marker"]
        before, after = ("present" if change[key] else "absent" for key in ("before", "after"))
        console.print(f"Test marker  {before} → {after}")
        timeout = payload["timeout_seconds"]
        if transaction_state == "pending":
            transaction_id = payload["transaction_id"]
            console.print(f"Run vpn confirm {transaction_id} within {timeout}s.")
        else:
            console.print(f"Automatic rollback after {timeout}s.")
    elif transaction_state == "idle":
        console.print("No recovery pending.")
    else:
        result = "confirmed" if transaction_state == "confirmed" else "rolled back"
        console.print(f"✓ {payload['transaction_id']} {result}", style="green")


def main_label(main: Report) -> Text:
    key = main_state(main)
    label, style = STATES.get(key, ("Unverified", "yellow"))
    return Text(label, style=style)


def _main_status(console: Console, main: Report) -> None:
    protection = "Default network" if main["protection"] == "default" else main["protection"]
    console.print(f"{main['profile']}  {main_label(main).plain}  ·  {protection}")
    if mode := main.get("kill_switch"):
        console.print(f"Kill Switch  {mode.capitalize()}")
    if mode := main.get("public_access"):
        console.print(f"Public Access  {mode.capitalize()}")


def _main_preview(console: Console, payload: Report, verbose: bool) -> None:
    blocked = payload["preview_state"] == "blocked"
    status = "Preview blocked" if blocked else "Main VPN preview"
    console.print(f"{payload['profile']}  {status}", style="yellow" if blocked else "bold")
    labels = {
        "host": "Host traffic",
        "dns": "DNS",
        "ipv6": "IPv6",
        "docker_bridge": "Docker bridge",
        "ssh": "SSH",
        "tailscale": "Tailscale",
        "proxy": "Proxy",
    }
    _fields(console, {label: payload["impact"][key] for key, label in labels.items()}, width=15)
    console.print(f"Kill Switch  {payload['kill_switch'].capitalize()}")
    if mode := payload.get("public_access"):
        console.print(f"Public Access  {mode.capitalize()}")
    for reason in payload["reasons"]:
        console.print("! " + reason["message"], style="yellow")
    if verbose:
        console.print("Local checks", style="bold")
        _fields(
            console,
            {
                key.replace("_", " ").capitalize(): state.replace("_", " ")
                for key, state in payload["checks"].items()
            },
        )
    if warning := payload.get("warning"):
        console.print(warning, style="yellow")
    console.print("No changes applied.", style="dim")


def _profile_change(console: Console, payload: Report) -> None:
    name = payload["profile"]
    if not payload["changed"]:
        console.print(f"{name}  Profile already matches the requested change")
        return
    if not payload["dry_run"]:
        state = "reconnected" if payload["reconnect"] else "offline"
        console.print(f"✓ {name} updated  ·  {state}", style="green")
        return
    before, after = payload["before"], payload["after"]
    console.print(f"{name}  Profile change preview", style="bold")
    for label, field in (("Endpoint", "endpoint"), ("Private key", "key_name"), ("Label", "label")):
        old, new = before[field] or "—", after[field] or "—"
        console.print(f"{label}  {old}" if old == new else f"{label}  {old} → {new}")
    if before["server_public_key"] != after["server_public_key"]:
        console.print(
            f"Server key  {before['server_public_key'][:12]} → {after['server_public_key'][:12]}"
        )
    if port := payload["proxy_port"]:
        console.print(f"SOCKS5  socks5://127.0.0.1:{port}")
    console.print(
        "The active profile will reconnect."
        if payload["reconnect"]
        else "The profile will stay offline."
    )
    if payload["reconnect"]:
        console.print(f"Confirmation  {payload['confirmation']}")


def schedule_fields(report: Report) -> Report:
    scheduled = report["scheduled_reconnect"]
    return {
        "Auto reconnect": report["reconnect"].capitalize(),
        **(
            {"Next retry": _time(report["reconnect_next_retry"])}
            if report["reconnect_next_retry"]
            else {}
        ),
        "Interval": describe_schedule(scheduled["interval_seconds"]),
        "Status": scheduled["status"].capitalize(),
        "Next reconnect": _time(scheduled["next_at"]),
        "IP before": scheduled["before_ip"],
        "IP after": scheduled["after_ip"],
    }


def duplicate_ip_fields(report: Report) -> Report:
    setting = report["auto_resolve_duplicate_ip"]
    status = setting["status"].capitalize()
    peers = ", ".join(setting["duplicates"])
    if peers:
        status += f" with {peers}"
    return {
        "Auto Resolve Duplicate IP": "On" if setting["enabled"] else "Off",
        "IP conflict": status if setting["enabled"] else None,
        **({"IP attempts": setting["attempts"]} if setting["attempts"] else {}),
        **({"IP reason": setting["reason"].replace("_", " ")} if setting.get("reason") else {}),
        **({"IP retry": _time(setting["next_retry"])} if setting.get("next_retry") else {}),
    }


def display(action: str, payload: Report, code: int, *, verbose: bool, no_color: bool) -> None:
    error = code != 0 and "message" in payload
    stream = sys.stderr if error else sys.stdout
    color = stream.isatty() and not no_color and "NO_COLOR" not in os.environ
    console = Console(
        file=stream,
        color_system="auto" if color else None,
        highlight=False,
        markup=False,
        emoji=False,
        force_terminal=color,
    )
    name = payload.get("profile", "")
    if error:
        message = payload["message"]
        console.print("✗ " + error_text(message), style="red")
    elif action in PROFILE_CHANGES:
        _profile_change(console, payload)
    elif action == "keys":
        if "keys" in payload:
            if not payload["keys"]:
                console.print("No private keys saved")
            else:
                table = Table("NAME", "PUBLIC KEY ID", "PROFILES", box=box.SIMPLE_HEAD)
                for key in payload["keys"]:
                    table.add_row(
                        key["name"], key["public_key"][:12], ", ".join(key["profiles"]) or "—"
                    )
                console.print(table)
        else:
            key = payload["key"]
            state = {True: "Saved", False: "Already saved"}.get(
                payload.get("created"), payload.get("message")
            )
            console.print(f"{key['name']}  ·  {key['public_key'][:12]}")
            if state:
                console.print(state)
            console.print("Profiles  " + (", ".join(key["profiles"]) or "—"))
    elif action == "schedule":
        console.print(f"{name} · Scheduled reconnect")
        _fields(console, schedule_fields(payload), width=17)
        if warning := payload.get("warning"):
            console.print(warning, style="yellow")
    elif action == "auto-resolve-duplicate-ip":
        console.print(name)
        _fields(console, duplicate_ip_fields(payload), width=25)
    elif action == "autostart":
        mode = payload["autostart"]
        boot = mode if payload["autostart_armed"] else ("off (saved)" if mode else "off")
        console.print(f"{name}  Autostart: {boot}  ·  Reconnect: {payload['reconnect']}")
        if payload.get("reconnect_reason") or payload.get("reconnect_attempts"):
            _fields(
                console,
                {
                    "Attempts": payload["reconnect_attempts"],
                    "Next retry": _time(payload.get("reconnect_next_retry")),
                    "Reason": payload["reconnect_reason"],
                },
            )
    elif action in {"exclude", "run"}:
        if "applications" in payload:
            console.print(
                "XFCE menu and matching Desktop/panel copies only. "
                "Custom commands may still use the main VPN."
            )
            table = Table("DESKTOP ID", "APP", "AVAILABILITY", box=box.SIMPLE_HEAD, pad_edge=False)
            for app in payload["applications"]:
                table.add_row(app["id"], Text(app["name"]), app["unavailable"] or "Available")
            console.print(table)
            return
        if "application" in payload:
            console.print(f"Started {payload['application']} via Direct.", style="green")
        elif payload["exclusions"]:
            table = Table("ID", "TYPE", "TARGET", "STATUS", box=box.SIMPLE_HEAD, pad_edge=False)
            for rule in payload["exclusions"]:
                kind = rule["type"]
                table.add_row(
                    f"{rule['id']:02}",
                    "IP" if kind == "ip" else kind.capitalize(),
                    rule["target"],
                    "Enabled" if rule["enabled"] else "Disabled",
                )
            console.print(table)
            if verbose:
                console.print(
                    "Open desktop rules from the XFCE menu. Legacy rules use vpn exclude launch ID."
                )
        else:
            console.print("No Direct rules.")
        if payload.get("desktop_enabled"):
            console.print("Close running instances. Use the XFCE menu or matching shortcuts.")
        console.print(payload["warning"], style="yellow")
        if "transaction_id" in payload:
            console.print(
                f"Run vpn confirm {payload['transaction_id']} within {payload['timeout_seconds']}s."
            )
    elif action in {"public-admin", "public-access"}:
        if access_mode := payload.get("public_access"):
            label = (
                "Saved Public Access"
                if payload.get("main_configured") is False
                else "Public Access"
            )
            console.print(f"{label}  {access_mode.capitalize()}")
            if action == "public-admin" and access_mode == "automatic":
                console.print("All eligible TCP/UDP services")
                return
        if "public_admin" in payload:
            grants = {item["service"]: item for item in payload["public_admin"]}
            for service in ("ssh", "xrdp"):
                if item := grants.get(service):
                    sources = ", ".join(item["sources"])
                    console.print(
                        f"{service.upper()}  {item['address']}:{item['port']} "
                        f"on {item['uplink']}  ←  {sources}"
                    )
                else:
                    console.print(f"{service.upper()}  Off")
        if warning := payload.get("warning"):
            console.print(warning, style="yellow")
        if payload.get("dry_run"):
            console.print("No changes applied.", style="dim")
        if "transaction_id" in payload:
            console.print(
                f"Run vpn confirm {payload['transaction_id']} within {payload['timeout_seconds']}s."
            )
    elif "main_vpn" in payload and action != "status" and "profiles" not in payload:
        _main_status(console, payload["main_vpn"])
        if warning := payload.get("warning"):
            console.print(warning, style="yellow")
        if payload.get("transaction_state") == "pending":
            transaction = payload["transaction_id"]
            console.print(f"Run vpn confirm {transaction} within {payload['timeout_seconds']}s.")
    elif action == "main":
        _main_preview(console, payload, verbose)
    elif "transaction_state" in payload:
        _recovery(console, payload)
    elif action == "doctor":
        _doctor(console, payload, verbose)
    elif action == "logs":
        _logs(console, payload, verbose)
    elif "profiles" in payload:
        _profiles(console, action, payload, verbose)
    elif action == "info" or (verbose and "state" in payload):
        _details(console, payload)
    elif action in {"down", "proxy-stop"} and payload.get("proxy_unit") == "failed":
        console.print(f"! {name} proxy failed to stop cleanly. Run vpn logs {name}", style="red")
    elif action == "down" and payload.get("state") == "inactive":
        console.print(f"✓ {name} disconnected", style="green")
    elif action == "proxy-stop" and payload.get("proxy_unit") == "inactive":
        console.print(f"✓ {name} proxy stopped", style="green")
    elif "state" in payload:
        if not payload["ready"]:
            phase = payload.get("auto_resolve_duplicate_ip", {}).get("status")
            if phase in {"checking", "resolving", "blocked"}:
                console.print(f"! {name}  {phase.capitalize()}", style="yellow")
                _fields(console, duplicate_ip_fields(payload), width=26)
            else:
                console.print(f"! {name}  {_reasons(payload) or 'Not ready'}", style="yellow")
        elif action == "ip":
            console.print(payload["public_ip"])
        elif action == "ready":
            console.print(f"✓ {name} ready  {payload['public_ip']}", style="green")
        else:
            console.print(f"✓ {name} connected", style="green")
            console.print(
                "  ".join(
                    filter(
                        None, [payload["public_ip"], payload.get("proxy"), "DNS " + _dns(payload)]
                    )
                )
            )
    else:
        verb = {
            "import": "imported",
            "replace": "updated",
            "delete": "deleted",
            "label": "renamed",
            "proxy-add": "proxy configured",
        }[action]
        detail = payload.get("proxy") or payload.get("label") or ""
        console.print(f"✓ {name} {verb}  {detail}".rstrip(), style="green")
