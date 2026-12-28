"""Read-only host inventory for the main VPN preview."""

import json
import re
from collections.abc import Iterable
from ipaddress import ip_address, ip_interface, ip_network
from pathlib import Path
from typing import Any

from vpn_manager.linux.inspection import read_lines

LEGACY_TABLES = (Path("/proc/net/ip_tables_names"), Path("/proc/net/ip6_tables_names"))
TAIL_ROUTES = (ip_network("100.64.0.0/10"), ip_network("fd7a:115c:a1e0::/48"))
TAIL_RULES = {
    5210: ("table", "main"),
    5230: ("table", "default"),
    5250: ("action", "unreachable"),
    5270: ("table", "52"),
}
ADMIN_PROCESSES = re.compile(r'"(?:sshd(?:-[a-z]+)?|xrdp(?:-sesman)?)"')
STANDARD_RULES = {("local", 0), ("main", 32766), ("default", 32767)}
MAIN_FIREWALL_TABLES = ("vpn_manager_main", "vpn_manager_dns")
LAN_NETWORKS = tuple(
    map(
        ip_network,
        (
            "10.0.0.0/8",
            "172.16.0.0/12",
            "192.168.0.0/16",
            "169.254.0.0/16",
            "fc00::/7",
            "fe80::/10",
        ),
    )
)


def private_lan(network: str) -> bool:
    value = ip_network(network)
    return any(value.version == local.version and value.subnet_of(local) for local in LAN_NETWORKS)


def rows(arguments: list[str]) -> list[dict[str, Any]] | None:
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


def connected_lan_route(route: dict[str, Any]) -> tuple[str, str] | None:
    device, network = route.get("dev"), route.get("dst")
    if (
        route.get("table", "main") == "main"
        and route.get("type", "unicast") == "unicast"
        and route.get("protocol") == "kernel"
        and not route.keys() & {"gateway", "via", "multipath", "nexthops", "nhid", "encap"}
        and isinstance(device, str)
        and device
        and isinstance(network, str)
        and network != "default"
    ):
        try:
            if private_lan(network):
                return device, str(ip_network(network))
        except ValueError:
            pass
    return None


def _default_uplink(
    family: str,
    routes: list[dict[str, Any]],
    approved_lan: set[tuple[str, str]] | None = None,
) -> tuple[str, str | None]:
    defaults = [route for route in routes if route.get("dst") == "default"]
    if len(defaults) > 1:
        return "conflict", None
    if not defaults:
        return ("unknown" if family == "-4" else "no_default"), None
    route = defaults[0]
    device = route.get("dev")
    if not isinstance(device, str) or not device or not _ordinary_route(route):
        return "conflict", None
    try:
        gateway = ip_address(route.get("gateway"))
    except ValueError:
        return "gateway_unsupported", None
    if (
        gateway.version != int(family[-1])
        or "via" in route
        or "onlink" in route.get("flags", [])
        or gateway.is_unspecified
        or getattr(gateway, "scope_id", None) is not None
    ):
        return "gateway_unsupported", None
    # Boot can validate the gateway only through a saved, connected LAN
    # prefix on this uplink. Reject recursive or off-link gateway routes.
    for candidate in routes:
        if not _ordinary_route(candidate):
            continue
        if (
            (lan := connected_lan_route(candidate))
            and lan[0] == device
            and (approved_lan is None or lan in approved_lan)
            and gateway in ip_network(lan[1])
        ):
            return "standard", device
    return "gateway_unsupported", None


def upgrade_gateways_supported(
    uplinks: tuple[str, ...],
    local: tuple[tuple[str, str], ...],
) -> bool:
    """Check live main-table defaults against the LAN prefixes saved for boot."""
    approved_lan = set(local)
    observed_uplinks = set()
    for family in ("-4", "-6"):
        routes = rows(["ip", "-j", family, "route", "show", "table", "main"])
        if routes is None:
            return False
        state, device = _default_uplink(family, routes, approved_lan)
        if device is not None:
            observed_uplinks.add(device)
        elif state != "no_default":
            return False
    return observed_uplinks == set(uplinks)


def routing(
    family: str, addresses: Iterable[str], *, tailscale: bool = False
) -> tuple[str, str | None]:
    """Report the baseline routing and the single default uplink, if any."""
    routes = rows(["ip", "-j", family, "route", "show", "table", "all"])
    rules = rows(["ip", "-j", family, "rule", "show"])
    version = int(family[-1])
    if routes is None or not rules:
        return "unknown", None
    standard = set()
    tail_rules = set()
    for rule in rules:
        table, priority = rule.get("table"), rule.get("priority")
        if tailscale and type(priority) is int and priority in TAIL_RULES:
            field, value = TAIL_RULES[priority]
            expected = {field: value, "src": "all"}
            if priority != 5270:
                expected.update(fwmark="0x80000", fwmask="0xff0000")
            if (
                priority in tail_rules
                or {key: item for key, item in rule.items() if key not in {"priority", "protocol"}}
                != expected
            ):
                return "conflict", None
            tail_rules.add(priority)
            continue
        if not isinstance(table, str) or type(priority) is not int:
            return "unknown", None
        entry = (table, priority)
        if (
            entry not in STANDARD_RULES
            or entry in standard
            or rule.get("src") != "all"
            or rule.keys() - {"table", "priority", "src", "protocol"}
        ):
            return "conflict", None
        standard.add(entry)
    if tail_rules and tail_rules != TAIL_RULES.keys():
        return "conflict", None
    if not {("local", 0), ("main", 32766)} <= standard:
        return "unknown", None
    tunnel_networks = [ip_interface(address).network for address in addresses]
    for route in routes:
        table = route.get("table", "main")
        destination = route.get("dst")
        if table not in ("main", "local", "52") or (table == "52" and not tail_rules):
            return "conflict", None
        if destination == "default":
            if table != "main":
                return "conflict", None
            continue
        if not isinstance(destination, str):
            return "unknown", None
        try:
            network = ip_network(destination)
        except (TypeError, ValueError):
            return "unknown", None
        if network.version != version:
            return "unknown", None
        if table == "52" and (
            route.get("dev") != "tailscale0" or not network.subnet_of(TAIL_ROUTES[version == 6])
        ):
            return "conflict", None
        if table == "main" and (
            route.keys() & {"gateway", "via", "multipath", "nexthops", "nhid", "encap"}
            and not private_lan(destination)
        ):
            return "conflict", None
        if network.prefixlen <= 1 or any(network.overlaps(tunnel) for tunnel in tunnel_networks):
            return "conflict", None
    if tailscale and version == 4 and not tail_rules:
        return "conflict", None
    return _default_uplink(family, routes)


def endpoint_state(
    host: str, ipv4_uplink: str | None, ipv6_uplink: str | None, *, mark: str | None = None
) -> str:
    try:
        address = ip_address(host)
    except ValueError:
        return "hostname"
    uplink = ipv4_uplink if address.version == 4 else ipv6_uplink
    if uplink is None:
        return "unknown"
    arguments = ["ip", "-j", f"-{address.version}", "route", "get", "fibmatch", str(address)]
    if mark is not None:
        arguments.extend(("mark", mark))
    matches = rows(arguments)
    if matches is None or len(matches) != 1:
        return "unknown"
    route = matches[0]
    if route.get("dev") != uplink or not _ordinary_route(route):
        return "conflict"
    return "uplink"


def host_links() -> dict[str, str] | None:
    links_data = rows(["ip", "-j", "-d", "link", "show"])
    if not links_data:
        return None
    links = {}
    for row in links_data:
        name = row.get("ifname")
        info = row.get("linkinfo", {})
        kind = info.get("info_kind") if isinstance(info, dict) else None
        if not isinstance(name, str) or not name or not isinstance(info, dict):
            return None
        if "info_kind" in info and not isinstance(kind, str):
            return None
        links[name] = kind or str(row.get("link_type", ""))
    return links if "lo" in links else None


def nft_objects(arguments: list[str]) -> list[dict[str, Any]] | None:
    data = read_lines(["nft", "-j", *arguments])
    if data is None:
        return None
    try:
        entries = json.loads("\n".join(data))["nftables"]
    except (KeyError, TypeError, ValueError):
        return None
    if not isinstance(entries, list) or not all(
        isinstance(entry, dict) and all(isinstance(value, dict) for value in entry.values())
        for entry in entries
    ):
        return None
    return entries


def nftables_service_state() -> str:
    """Reject a startable unit that can replace the global ruleset."""
    lines = read_lines(
        [
            "systemctl",
            "show",
            "--property=LoadState,ActiveState,UnitFileState",
            "nftables.service",
        ]
    )
    fields = dict(line.split("=", 1) for line in (lines or ()) if "=" in line)
    load, active = fields.get("LoadState"), fields.get("ActiveState")
    if not load or not active:
        return "unknown"
    if active == "inactive" and (
        load == "not-found" or (load == "masked" and fields.get("UnitFileState") == "masked")
    ):
        return "compatible"
    return "service_unsupported"


def firewall_rules_state() -> str:
    entries = nft_objects(["list", "ruleset"])
    if entries is None:
        return "unknown"
    for entry in entries:
        if "flowtable" in entry:
            return "unverified"
        if entry.get("table", {}).get("name") in ("vpn_manager", *MAIN_FIREWALL_TABLES):
            return "conflict"
    for path in LEGACY_TABLES:
        try:
            if "mangle" in path.read_text(encoding="ascii").splitlines():
                return "unverified"
        except FileNotFoundError:
            continue
        except (OSError, UnicodeError):
            return "unknown"
    return "compatible"


def admin_access(trusted: tuple[str, ...] = (), *, tailscale: bool = False) -> str:
    lines = read_lines(["ss", "-H", "-n", "-t", "-a", "-p"])
    if lines is None:
        return "unknown"
    listening = False
    preserved = False
    private = tuple(map(ip_network, trusted))
    for line in lines:
        fields = line.split(maxsplit=5)
        if len(fields) < 5 or not fields[3].rpartition(":")[2].isdigit():
            return "unknown"
        state, local = fields[0], fields[3]
        process = fields[5] if len(fields) == 6 else ""
        if local.rpartition(":")[2] not in {"22", "3389"} and not ADMIN_PROCESSES.search(process):
            continue
        if state not in {"LISTEN", "TIME-WAIT"}:
            try:
                peer = ip_address(fields[4].rpartition(":")[0].strip("[]").split("%")[0])
            except ValueError:
                return "unknown"
            if peer.version == 6 and peer.ipv4_mapped is not None:
                peer = peer.ipv4_mapped
            if not (peer.is_loopback or any(peer in network for network in private)):
                return "in_use"
            if tailscale and any(peer in network for network in TAIL_ROUTES):
                routes = rows(["ip", "-j", f"-{peer.version}", "route", "get", str(peer)])
                if not routes or routes[0].get("dev") != "tailscale0":
                    return "in_use"
            preserved = True
        listening |= state == "LISTEN"
    if preserved:
        return "preserved"
    return "listening" if listening else "not_detected"


def admin_listener(process: str, address: str, port: int) -> bool:
    names = re.compile(r'"(?:' + process + r')"')
    for family, hosts in (("-4", {address, "0.0.0.0", "*"}), ("-6", {"[::]", "*"})):
        lines = read_lines(["ss", "-H", family, "-lntpeO"])
        if lines is None:
            return False
        for line in lines:
            fields = line.split(maxsplit=5)
            if (
                len(fields) == 6
                and fields[3] in {f"{host}:{port}" for host in hosts}
                and (
                    names.search(fields[5]) and (family == "-4" or "v6only:0" in fields[5].split())
                )
            ):
                return True
    return False


def public_admin_path(device: str, address: str, sources: tuple[str, ...]) -> bool:
    routes = rows(["ip", "-j", "-4", "route", "show", "table", "main"])
    links = rows(["ip", "-j", "-4", "address", "show", "dev", device])
    if routes is None or _default_uplink("-4", routes) != ("standard", device) or not links:
        return False
    if not any(
        item.get("local") == address and item.get("scope") == "global"
        for item in links[0].get("addr_info", ())
    ):
        return False
    allowed = tuple(map(ip_network, sources))
    # The marked reply uses the main table. Reject any more specific route
    # that would shadow the verified physical default for any allowed source.
    return not any(
        ip_network(route["dst"]).overlaps(source)
        for route in routes
        if route.get("dst") not in (None, "default")
        for source in allowed
    )


def automatic_public_bindings(
    uplinks: tuple[str, ...],
    local: tuple[tuple[str, str], ...],
    direct_gateways: dict[str, str] | None = None,
) -> tuple[tuple[str, str], ...]:
    routes = rows(["ip", "-j", "-4", "route", "show", "table", "main"])
    if routes is None:
        return ()
    status, device = _default_uplink("-4", routes, set(local))
    if status != "standard" or device not in uplinks:
        return ()
    links = rows(["ip", "-j", "-4", "address", "show", "dev", device])
    if not links or len(links) != 1 or links[0].get("ifname") != device:
        return ()
    try:
        local_v4 = [(dev, ip_network(net)) for dev, net in local if ":" not in net]
        # Each verified Direct veth adds exactly one kernel route after activation.
        gateways = direct_gateways or {}
        networks = {dev: ip_interface(gw + "/30").network for dev, gw in gateways.items()}
        seen = set()
        # Specific routes for remote sources must not shadow the physical
        # return path. Connected LAN routes already have their own policy.
        for route in routes:
            if route["dst"] == "default":
                continue
            destination = ip_network(route["dst"])
            dev = route.get("dev")
            if dev in networks:
                if (
                    dev in seen
                    or dev in uplinks
                    or destination != networks[dev]
                    or not _ordinary_route(route)
                    or route.get("protocol") != "kernel"
                    or route.get("scope") != "link"
                    or route.get("prefsrc") != gateways[dev]
                    or route.get("flags", []) != []
                    or route.keys()
                    - {"type", "table", "dst", "dev", "protocol", "scope", "prefsrc", "flags"}
                ):
                    return ()
                seen.add(dev)
                continue
            if any(destination.overlaps(net) for net in networks.values()):
                return ()
            if not any(destination.subnet_of(net) for _, net in local_v4) and (
                route.get("dev") != device or not _ordinary_route(route)
            ):
                return ()
        if seen != networks.keys():
            return ()
        addresses = {
            ip_address(item["local"])
            for item in links[0]["addr_info"]
            if item.get("family") == "inet" and item.get("scope") == "global"
        }
        return tuple(
            (device, str(address))
            for address in sorted(addresses)
            if any(dev == device and address in net for dev, net in local_v4)
        )
    except (KeyError, TypeError, ValueError):
        return ()


def tailscale_state(links: dict[str, str] | None) -> str:
    if links is None:
        return "unknown"
    if links.get("tailscale0") == "tun":
        return "mesh"
    if any(name.startswith("tailscale") for name in links):
        return "detected"
    lines = read_lines(
        [
            "systemctl",
            "list-units",
            "--all",
            "--plain",
            "--no-legend",
            "tailscaled.service",
        ]
    )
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
