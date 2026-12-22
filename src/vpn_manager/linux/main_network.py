"""Read-only host inventory for the main VPN preview."""

import json
import re
from collections.abc import Iterable
from ipaddress import ip_address, ip_interface, ip_network
from pathlib import Path
from typing import Any

from vpn_manager.linux.inspection import read_lines

LEGACY_TABLES = (Path("/proc/net/ip_tables_names"), Path("/proc/net/ip6_tables_names"))
ADMIN_PROCESSES = re.compile(r'"(?:sshd(?:-[a-z]+)?|xrdp(?:-sesman)?)"')
STANDARD_RULES = {("local", 0), ("main", 32766), ("default", 32767)}


def _rows(arguments: list[str]) -> list[dict[str, Any]] | None:
    lines = read_lines(arguments)
    if lines is not None:
        try:
            value = json.loads("\n".join(lines))
        except ValueError:
            return None
        if isinstance(value, list) and all(isinstance(row, dict) for row in value):
            return value
    return None


def _ordinary_route(route: dict[str, Any]) -> bool:
    flags = route.get("flags", [])
    return (
        route.get("table", "main") == "main"
        and route.get("type", "unicast") == "unicast"
        and not route.keys() & {"multipath", "nexthops", "nhid", "from", "encap"}
        and isinstance(flags, list)
        and "linkdown" not in flags
    )


def routing(family: str, addresses: Iterable[str]) -> tuple[str, str | None]:
    """Report the baseline routing and the single default uplink, if any."""
    routes = _rows(["ip", "-j", family, "route", "show", "table", "all"])
    rules = _rows(["ip", "-j", family, "rule", "show"])
    version = int(family[-1])
    if routes is None or not rules:
        return "unknown", None
    standard = set()
    for rule in rules:
        table, priority = rule.get("table"), rule.get("priority")
        if not isinstance(table, str) or type(priority) is not int:
            return "unknown", None
        entry = (table, priority)
        if (
            entry not in STANDARD_RULES or entry in standard or rule.get("src") != "all"
            or rule.keys() - {"table", "priority", "src", "protocol"}
        ):
            return "conflict", None
        standard.add(entry)
    if not {("local", 0), ("main", 32766)} <= standard:
        return "unknown", None
    tunnel_networks = [ip_interface(address).network for address in addresses]
    devices = []
    for route in routes:
        if route.get("table", "main") not in ("main", "local"):
            return "conflict", None
        destination = route.get("dst")
        if destination == "default":
            device = route.get("dev")
            if not isinstance(device, str) or not device or not _ordinary_route(route):
                return "conflict", None
            devices.append(device)
            continue
        if not isinstance(destination, str):
            return "unknown", None
        try:
            network = ip_network(destination)
        except (TypeError, ValueError):
            return "unknown", None
        if network.version != version:
            return "unknown", None
        if network.prefixlen <= 1 or any(network.overlaps(tunnel) for tunnel in tunnel_networks):
            return "conflict", None
    if len(devices) > 1:
        return "conflict", None
    if not devices:
        return ("unknown" if version == 4 else "no_default"), None
    return "standard", devices[0]


def endpoint_state(host: str, ipv4_uplink: str | None, ipv6_uplink: str | None) -> str:
    try:
        address = ip_address(host)
    except ValueError:
        return "hostname"
    uplink = ipv4_uplink if address.version == 4 else ipv6_uplink
    if uplink is None:
        return "unknown"
    rows = _rows(["ip", "-j", f"-{address.version}", "route", "get", "fibmatch", str(address)])
    if rows is None or len(rows) != 1:
        return "unknown"
    route = rows[0]
    if route.get("dev") != uplink or not _ordinary_route(route):
        return "conflict"
    return "uplink"


def host_links() -> dict[str, str] | None:
    rows = _rows(["ip", "-j", "-d", "link", "show"])
    if not rows:
        return None
    links = {}
    for row in rows:
        name = row.get("ifname")
        info = row.get("linkinfo", {})
        kind = info.get("info_kind") if isinstance(info, dict) else None
        if not isinstance(name, str) or not name or not isinstance(info, dict):
            return None
        if "info_kind" in info and not isinstance(kind, str):
            return None
        links[name] = kind or str(row.get("link_type", ""))
    return links if "lo" in links else None


def firewall_state() -> str:
    data = read_lines(["nft", "-j", "list", "tables"])
    if data is None:
        return "unknown"
    try:
        entries = json.loads("\n".join(data))["nftables"]
        if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
            return "unknown"
        names = [entry["table"]["name"] for entry in entries if "metainfo" not in entry]
        if not all(isinstance(name, str) and name for name in names):
            return "unknown"
    except (KeyError, TypeError, ValueError):
        return "unknown"
    legacy = False
    for path in LEGACY_TABLES:
        try:
            legacy |= bool(path.read_text(encoding="ascii").strip())
        except FileNotFoundError:
            continue
        except (OSError, UnicodeError):
            return "unknown"
    if "vpn_manager" in names:
        return "conflict"
    return "unverified" if names or legacy else "clear"


def admin_access() -> str:
    lines = read_lines(["ss", "-H", "-n", "-t", "-a", "-p"])
    if lines is None:
        return "unknown"
    listening = False
    for line in lines:
        fields = line.split(maxsplit=5)
        if len(fields) < 5 or not fields[3].rpartition(":")[2].isdigit():
            return "unknown"
        state, local = fields[0], fields[3]
        process = fields[5] if len(fields) == 6 else ""
        if local.rpartition(":")[2] not in {"22", "3389"} and not ADMIN_PROCESSES.search(process):
            continue
        if state not in {"LISTEN", "TIME-WAIT"}:
            return "in_use"
        listening |= state == "LISTEN"
    return "listening" if listening else "not_detected"


def tailscale_state(links: dict[str, str] | None) -> str:
    if links is None:
        return "unknown"
    if any(name.startswith("tailscale") for name in links):
        return "detected"
    lines = read_lines([
        "systemctl", "list-units", "--all", "--plain", "--no-legend", "tailscaled.service",
    ])
    if lines is None or len(lines) > 1:
        return "unknown"
    if not lines:
        return "not_detected"
    fields = lines[0].split()
    if len(fields) < 4 or fields[0] != "tailscaled.service":
        return "unknown"
    if fields[2] in {"inactive", "failed"}:
        return "not_detected"
    return "detected"
