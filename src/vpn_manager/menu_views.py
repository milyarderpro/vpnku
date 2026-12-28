"""Read-only presentation of structured VPN reports."""

from typing import Any

from rich.cells import cell_len
from rich.table import Table
from rich.text import Text

from vpn_manager.menu_terminal import one_line
from vpn_manager.messages import EVENTS
from vpn_manager.output import EMPTY, Report, _dns, _reasons, _time, main_label

STATUS = {
    "healthy": ("Online", "green"),
    "verified": ("Online", "green"),
    "inactive": ("Offline", "dim"),
    "down": ("Offline", "dim"),
    "default": ("Default network", "dim"),
    "absent": ("Not configured", "dim"),
    "blocked": ("Blocked", "red"),
    "checking": ("Checking", "yellow"),
    "resolving": ("Resolving", "yellow"),
    "degraded": ("Degraded", "yellow"),
    "connecting": ("Connecting", "yellow"),
    "active": ("Active", "green"),
    "unverified": ("Unverified", "yellow"),
    "pending": ("Recovery", "yellow"),
}


def state(value: str | None) -> Text:
    label, style = STATUS.get(value, ("Unknown", "yellow"))
    return Text(label, style=style)


def fields(values: dict[str, Any], other: dict[str, Any] | None = None) -> Table:
    grid = Table.grid(padding=(0, 2))
    for _ in range(4 if other else 2):
        grid.add_column()
    left = list(values.items())
    pairs = zip(left, other.items(), strict=True) if other else ((pair, ()) for pair in left)
    for pair, extra in pairs:
        cells = []
        for label, value in (pair, extra) if extra else (pair,):
            cells += [
                Text(label, style="dim"),
                value
                if isinstance(value, Text)
                else Text(str(value) if value is not None and value != "" else EMPTY),
            ]
        grid.add_row(*cells)
    return grid


def title(text: str) -> Text:
    return Text(one_line(text), style="bold")


def dashboard_summary(report: Report, width: int) -> Table:
    rows, main = report["profiles"], report.get("main_vpn") or {}
    left = {
        "Main VPN": main_label(main) if main else state("absent"),
        "Main IP": main.get("public_ip"),
        "Profiles": f"{sum(row['state'] == 'healthy' for row in rows)}/{len(rows)} online",
    }
    right = {
        "Protection": state(main.get("protection", "absent")),
        "DNS": _dns(main),
        "SOCKS5": f"{sum(row.get('proxy_unit') == 'active' for row in rows)} active",
    }
    return fields(left, right) if width >= 60 else fields(left | right)


def dashboard_rows(report: Report, width: int) -> tuple[str, list[tuple[str, str]]]:
    wide = width >= 70
    columns = (11, 16, 11, 15, 5) if wide else (11, 11, 5)
    main = (report.get("main_vpn") or {}).get("profile")

    def layout(values: tuple[str, ...]) -> str:
        parts = []
        for value, size in zip(values, columns, strict=True):
            text = Text(one_line(value))
            text.truncate(size, overflow="ellipsis")
            parts.append(text.plain + " " * (size - cell_len(text.plain)))
        return ("  " if wide else " ").join(parts).rstrip()

    rows = []
    for row in sorted(
        report["profiles"], key=lambda item: (item["profile"] != main, item["profile"])
    ):
        name = row["profile"]
        label = state(
            "pending"
            if row.get("replacement_pending") and not row.get("menu_unverified")
            else row["state"]
        ).plain
        if name == main:
            label = main_label(report["main_vpn"]).plain
        port = "MAIN" if name == main else str(row.get("proxy_port") or EMPTY)
        values = (name, row.get("label") or EMPTY, label, row.get("public_ip") or EMPTY, port)
        rows.append((name, layout(values if wide else (name, label, port))))
    header = layout(
        ("PROFILE", "LOCATION", "STATUS", "PUBLIC IP", "PORT")
        if wide
        else ("PROFILE", "STATUS", "PORT")
    )
    return "  " + header, rows


def profile_summary(row: Report, config: Report, main: Report | None) -> Table:
    common = {
        "Public IP": row.get("public_ip"),
        "DNS": _dns(row),
        "Autostart": (
            "Enabled"
            if config["autostart_armed"]
            else "Unarmed"
            if config["autostart"]
            else "Disabled"
        ),
        "Reconnect": config["reconnect"].capitalize(),
    }
    if config.get("reconnect_reason"):
        common.update(
            {
                "Attempts": config["reconnect_attempts"],
                "Next retry": _time(config.get("reconnect_next_retry")),
                "Retry reason": config["reconnect_reason"],
            }
        )
    if main:
        return fields(
            {
                "Connection": (
                    Text("Verified", style="green")
                    if main["connection"] == "verified"
                    else main_label(main)
                ),
                "Protection": state(main["protection"]),
                "Kill Switch": main.get("kill_switch", "on").capitalize(),
                "Public Access": main["public_access"].capitalize(),
                **common,
            }
        )
    proxy_unit = row.get("proxy_unit")
    return fields(
        {
            "Endpoint": config.get("endpoint"),
            "SOCKS5": row.get("proxy"),
            **({"Proxy state": proxy_unit.capitalize()} if proxy_unit else {}),
            "Private key": config.get("key_name"),
            **common,
        }
    )


def profile_details(row: Report, config: Report, main: Report | None) -> Table:
    return fields(
        {
            "Profile": row["profile"],
            "Location": row.get("label"),
            "Endpoint": config.get("endpoint"),
            "Private key": config.get("key_name"),
            "Link": row.get("tunnel_link"),
            "Tunnel unit": row.get("tunnel_unit"),
            "Public IP": row.get("public_ip"),
            "Tunnel IP": row.get("tunnel_public_ip"),
            "SOCKS5": row.get("proxy"),
            "Proxy state": row.get("proxy_unit"),
            "Proxy IP": row.get("proxy_public_ip"),
            "DNS": (_dns(main) if main else _dns(row)),
            "Reason": _reasons(row),
            "Duplicate IP": ", ".join(row.get("duplicates", ())),
            "Reconnect tries": config["reconnect_attempts"],
            "Checked": _time(row.get("checked_at")),
        }
    )


def event_lines(report: Report) -> list[Text]:
    lines = []
    for stamp, source, event in report["entries"][-30:]:
        level, detail = EVENTS.get(event, ("WARN", "Unknown event"))
        color = {"INFO": "cyan", "WARN": "yellow", "ERROR": "red"}[level]
        when = _time(stamp / 1_000_000 if stamp else None)
        lines.append(Text.assemble((when, "dim"), "  ", (level, color), f"  {source}  {detail}"))
    return lines or [Text("No events", style="dim")]
