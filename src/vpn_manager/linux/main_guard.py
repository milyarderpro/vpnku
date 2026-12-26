"""App-owned firewall, policy routes and WireGuard link for the main VPN."""

import json
import re
import socket
from dataclasses import dataclass, replace
from ipaddress import IPv4Address, IPv4Network, collapse_addresses, ip_network
from pathlib import Path
from typing import Any

from vpn_manager.config import PUBLIC_ACCESS_MODES
from vpn_manager.errors import VpnError
from vpn_manager.linux import direct, main_network, wireguard
from vpn_manager.linux.commands import run
from vpn_manager.wg_config import WireGuardConfig

DEVICE = "vpmmain0"
TABLE, DNS_TABLE = main_network.MAIN_FIREWALL_TABLES
ROUTE_TABLE = "51842"
LAN_TABLE = "51843"
BRIDGE_TABLE = "51844"
APP_ROUTE_METRIC = 18042
DISCARD_METRIC = 32760
FAMILIES = ("-4", "-6")
# networkd discards other rule protocols on startup. Keep the app's specific
# selectors and reserved priorities without changing networkd's global policy.
ROUTE_PROTOCOL = "kernel"
DNS_PORTS = ((17, 53), (17, 853), (17, 5353), (17, 5355), (6, 53), (6, 853), (6, 5355))
# A bound local DNS socket can miss the tunnel table. Stop before the LAN
# and Direct lookups. Forwarded DNS from the Direct app has a different iif.
DNS_ROUTE_RULES = {
    priority: (number, port, action)
    for start, action in ((5111, ("lookup", ROUTE_TABLE)), (5118, ("unreachable",)))
    for priority, (number, port) in enumerate(DNS_PORTS, start)
}
IP_PROTOCOL_NAMES = {6: "tcp", 17: "udp"}
DNS_DESTINATIONS = (("udp", "{ 53, 853, 5353, 5355 }"), ("tcp", "{ 53, 853, 5355 }"))
DNS_DROPS = tuple(f"{protocol} dport {ports} drop" for protocol, ports in DNS_DESTINATIONS)
ROUTE_RULES = (
    ("pref", "5100", "fwmark", wireguard.TRANSPORT_MARK, "lookup", "main"),
    ("pref", "32756", "iif", "lo", "lookup", LAN_TABLE),
    ("pref", "32757", "iif", DEVICE, "lookup", BRIDGE_TABLE),
    ("pref", "32761", "lookup", ROUTE_TABLE),
    ("pref", "32762", "unreachable"),
    *(
        ("pref", str(priority), "iif", "lo", "ipproto", str(number), "dport", str(port), *action)
        for priority, (number, port, action) in DNS_ROUTE_RULES.items()
    ),
)
LEGACY_RULE = ("pref", "32760", "lookup", "main", "suppress_prefixlength", "0")
IFNAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}")
TOKEN = re.compile(r"[0-9a-f]{32}")
RP_FILTER_DIR = Path("/proc/sys/net/ipv4/conf")
TAIL_NETWORKS = ("100.64.0.0/10", "fd7a:115c:a1e0::/48")
PUBLIC_ADMIN_MARK = "0x8000000"
PUBLIC_ADMIN_PREF = 5101
PUBLIC_ADMIN_RULE = (
    "pref",
    str(PUBLIC_ADMIN_PREF),
    "iif",
    "lo",
    "fwmark",
    f"{PUBLIC_ADMIN_MARK}/{PUBLIC_ADMIN_MARK}",
    "lookup",
    "main",
)
PUBLIC_ADMIN_SERVICES = {"ssh": r"sshd(?:-[a-z]+)?", "xrdp": "xrdp"}
RESERVED_PUBLIC_SOURCES = ("0.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "224.0.0.0/3")
NON_PUBLIC_V4 = (
    *(network for network in main_network.LAN_NETWORKS if network.version == 4),
    *map(IPv4Network, RESERVED_PUBLIC_SOURCES),
)
HOOKS = {
    "host_output": ("filter", "output", 100, "drop"),
    "host_input": ("filter", "input", 100, "accept"),
    "bridge_forward": ("filter", "forward", 100, "drop"),
    "bridge_post": ("nat", "postrouting", 95, "accept"),
    "dns_output": ("filter", "output", 99, "accept"),
    "public_admin_output": ("route", "output", -140, "accept"),
    "public_admin_post": ("filter", "postrouting", 90, "accept"),
}


@dataclass(frozen=True)
class PublicAdmin:
    service: str
    uplink: str
    address: str
    port: int
    sources: tuple[str, ...]

    def __post_init__(self) -> None:
        if (
            self.service not in PUBLIC_ADMIN_SERVICES
            or not IFNAME.fullmatch(self.uplink)
            or str(IPv4Address(self.address)) != self.address
            or not 1 <= len(self.sources) <= 16
            or len(set(self.sources)) != len(self.sources)
            or type(self.port) is not int
            or not 1 <= self.port <= 65535
        ):
            raise ValueError("Invalid public admin grant")
        for source in self.sources:
            network = IPv4Network(source)
            if (
                str(network) != source
                or network.prefixlen < 8
                or any(network.overlaps(reserved) for reserved in NON_PUBLIC_V4)
            ):
                raise ValueError("Invalid public admin source")


def decode_public_admin(items: list[dict[str, Any]]) -> tuple[PublicAdmin, ...]:
    if not isinstance(items, list):
        raise TypeError("Invalid public admin grants")
    grants = []
    for item in items:
        if not isinstance(item["sources"], (tuple, list)):
            raise TypeError("Invalid public admin sources")
        grants.append(PublicAdmin(**{**item, "sources": tuple(item["sources"])}))
    return tuple(grants)


@dataclass(frozen=True)
class Guard:
    uplinks: tuple[str, ...]
    local: tuple[tuple[str, str], ...]
    tailscale: bool
    ipv6: bool
    destinations: tuple[str, ...] = ()
    app: str | None = None
    track_direct: bool = False
    apps: tuple[str, ...] = ()
    public_admin: tuple[PublicAdmin, ...] = ()
    track_public_admin: bool = False
    public_access_mode: str | None = None
    public_bindings: tuple[tuple[str, str], ...] = ()
    passthrough: bool = False

    def app_links(self) -> tuple[tuple[str, str], ...]:
        legacy = ((self.app, direct.PEER),) if self.app else ()
        return (*legacy, *((name, direct.app_addresses(name)[1]) for name in self.apps))

    @property
    def public_mode(self) -> str:
        return self.public_access_mode or ("restricted" if self.public_admin else "disabled")

    @property
    def public_replies(self) -> bool:
        return self.public_mode == "automatic" or (
            self.public_mode == "restricted" and bool(self.public_admin)
        )

    def __post_init__(self) -> None:
        if (
            (self.app is not None and not direct.NAME.fullmatch(self.app))
            or self.app in self.apps
            or any(not direct.APP_NAME.fullmatch(name) for name in self.apps)
            or any(
                ip_network(net).version != 4
                or str(ip_network(net)) != net
                or ip_network(net).prefixlen < 8
                for net in self.destinations
            )
            or not self.uplinks
            or not all(IFNAME.fullmatch(name) for name in self.uplinks)
            or type(self.tailscale) is not bool
            or type(self.ipv6) is not bool
            or type(self.passthrough) is not bool
            or not all(
                IFNAME.fullmatch(device) and main_network.private_lan(network)
                for device, network in self.local
            )
            or type(self.track_public_admin) is not bool
            or (
                self.public_access_mode is not None
                and self.public_access_mode not in PUBLIC_ACCESS_MODES
            )
            or bool(self.public_bindings) != (self.public_mode == "automatic")
            or ((self.public_admin or self.public_bindings) and not self.track_public_admin)
            or len(set(self.public_bindings)) != len(self.public_bindings)
            or len({device for device, _ in self.public_bindings}) > 1
            or len({item.service for item in self.public_admin}) != len(self.public_admin)
            or len({(item.uplink, item.address, item.port) for item in self.public_admin})
            != len(self.public_admin)
            or any(
                uplink not in self.uplinks
                or not any(
                    device == uplink and ":" not in net and IPv4Address(address) in IPv4Network(net)
                    for device, net in self.local
                )
                for uplink, address in (
                    *self.public_bindings,
                    *((item.uplink, item.address) for item in self.public_admin),
                )
            )
        ):
            raise ValueError("Invalid main VPN guard")


def local_routes() -> tuple[tuple[str, str], ...]:
    entries = []
    for family in FAMILIES:
        routes = main_network.rows(["ip", "-j", family, "route", "show", "table", "main"])
        if routes is None:
            raise VpnError("Local routes could not be inspected.")
        for route in routes:
            if (entry := main_network.connected_lan_route(route)) and IFNAME.fullmatch(entry[0]):
                entries.append(entry)
    return tuple(sorted(set(entries)))


def prepare(uplinks: tuple[str, ...], *, tailscale: bool, ipv6: bool) -> Guard:
    try:
        guard = Guard(uplinks, local_routes(), tailscale, ipv6)
    except ValueError:
        raise VpnError("Local routes or uplink names are unsupported.") from None
    for device in uplinks:
        require_uplink_rp_filter(device)
    return guard


def require_uplink_rp_filter(device: str) -> None:
    try:
        reverse_filter = max(
            int((RP_FILTER_DIR / scope / "rp_filter").read_text(encoding="ascii"))
            for scope in ("all", device)
        )
    except (OSError, ValueError):
        raise VpnError("Uplink reverse-path filtering could not be checked.") from None
    if reverse_filter == 1:
        raise VpnError("Strict uplink reverse-path filtering is unsupported.")


def _public_admin_rules(
    guard: Guard, output: list[str], inbound: list[str]
) -> dict[str, list[str]]:
    reroute = []
    post = []
    tracked = f"ct mark & {PUBLIC_ADMIN_MARK} == {PUBLIC_ADMIN_MARK}"
    marked = f"meta mark & {PUBLIC_ADMIN_MARK} == {PUBLIC_ADMIN_MARK}"
    for item in guard.public_admin if guard.public_mode == "restricted" else ():
        sources = "{ " + ", ".join(item.sources) + " }"
        inbound.append(
            f'iifname "{item.uplink}" ip saddr {sources} ip daddr {item.address} '
            f"tcp dport {item.port} ct direction original ct state {{ new, established }} "
            f"ct mark set ct mark | {PUBLIC_ADMIN_MARK} accept"
        )
        reply = (
            f"ip saddr {item.address} ip daddr {sources} tcp sport {item.port} "
            "tcp dport != { 53, 853, 5355 } "
            f"ct direction reply ct state established {tracked}"
        )
        reroute.append(f"{reply} meta mark set meta mark | {PUBLIC_ADMIN_MARK}")
        output.append(f"{reply} {marked} accept")
        # OUTPUT retains the original hook device after a route-chain reroute.
        # Only POSTROUTING can verify the device on the final destination.
        post.append(f'oifname "{item.uplink}" {reply} {marked} accept')
    if guard.public_bindings:
        uplink = guard.public_bindings[0][0]
        addresses = "{ " + ", ".join(address for _, address in guard.public_bindings) + " }"
        excluded = sorted(
            set(RESERVED_PUBLIC_SOURCES) | {net for _, net in guard.local if ":" not in net}
        )
        # Adjacent prefixes can overlap. Merge them before emitting an anonymous nft set.
        sources = "{ " + ", ".join(map(str, collapse_addresses(map(IPv4Network, excluded)))) + " }"
        inbound.append(
            f'iifname "{uplink}" ip daddr {addresses} ip saddr != {sources} '
            "meta l4proto { tcp, udp } ct direction original ct state { new, established } "
            f"ct mark set ct mark | {PUBLIC_ADMIN_MARK} accept"
        )
        for protocol, ports in DNS_DESTINATIONS:
            reply = (
                f"ip saddr {addresses} ip daddr != {sources} {protocol} dport != {ports} "
                f"ct direction reply ct state established ct status confirmed {tracked}"
            )
            reroute.append(f"{reply} meta mark set meta mark | {PUBLIC_ADMIN_MARK}")
            output.append(f"{reply} {marked} accept")
            post.append(f'oifname "{uplink}" {reply} {marked} accept')
    if guard.track_public_admin:
        # A revoked connection must not move to the tunnel or to a Direct rule.
        inbound.append(f"{tracked} drop")
        output.append(f"{tracked} drop")
    if reroute:
        post.append(f"{tracked} drop")
        return {"public_admin_output": reroute, "public_admin_post": post}
    return {}


def _rules(guard: Guard, index: int | None) -> dict[str, list[str]]:
    devices = "{ " + ", ".join(f'"{name}"' for name in guard.uplinks) + " }"
    transport = f"oifname {devices} meta mark {wireguard.TRANSPORT_MARK} meta l4proto udp"
    output = [
        'oifname "lo" accept',
        f"{transport} ct mark set ct mark | 0x40000000 accept",
    ]
    # IPv4 can synthesize a link route when a device-bound socket gets a FIB
    # error. Check the actual output device in an independent table so losing
    # the main table still cannot send system DNS over the underlay.
    dns_output = ['oifname "lo" accept', f"{transport} accept"]
    inbound = [
        'iifname "lo" accept',
        "ct direction reply ct mark & 0x40000000 == 0x40000000 accept",
    ]
    public_admin = _public_admin_rules(guard, output, inbound)
    forward = []
    nat = []
    for name, address in guard.app_links():
        # Only the dedicated peer may forward to a physical uplink. Do not
        # expose host services, or allow a fallback to a bridge or the VPN.
        peer = f'iifname "{name}" ip saddr {address} oifname {devices}'
        inbound.insert(0, f'iifname "{name}" drop')
        forward.extend(
            (
                f"{peer} accept",
                (
                    f'iifname {devices} oifname "{name}" ip daddr {address} '
                    "ct direction reply ct state established,related accept"
                ),
                f'iifname "{name}" drop',
                f'oifname "{name}" drop',
            )
        )
        nat.append(f"{peer} masquerade")
    if guard.passthrough:
        # Ordinary host/bridge traffic keeps its original policy. Direct app
        # links retain their ingress isolation and uplink-only forwarding.
        return {
            "host_input": [f'iifname "{name}" drop' for name, _ in guard.app_links()],
            "bridge_forward": forward,
            "bridge_post": nat,
        }
    if guard.destinations:
        targets = "{ " + ", ".join(guard.destinations) + " }"
        # Never allow host DNS on a physical exception. A transport socket
        # already passed its own check above.
        path = f"oifname {devices} ip daddr {targets}"
        output.extend(
            (
                f"{path} udp dport {{ 53, 853, 5353, 5355 }} drop",
                f"{path} tcp dport {{ 53, 853, 5355 }} drop",
            )
        )
        # Connected LAN traffic (including SSH replies) belongs to the local
        # policy. Do not tag it as Direct or drop an existing unmarked session.
        for device in guard.uplinks:
            remote = f'oifname "{device}" ip daddr {targets}'
            for dev, net in guard.local:
                if (
                    dev == device
                    and ":" not in net
                    and any(ip_network(net).overlaps(ip_network(dst)) for dst in guard.destinations)
                ):
                    remote += f" ip daddr != {net}"
            output.extend(
                (
                    f"{remote} ct state established ct mark & 0x20000000 == 0 drop",
                    f"{remote} ct direction original ct mark set ct mark | 0x20000000 accept",
                )
            )
        inbound.append(
            f"iifname {devices} ip saddr {targets} ct direction reply "
            "ct mark & 0x20000000 == 0x20000000 accept"
        )
    if guard.track_direct:
        # Revoked sessions must not migrate to the tunnel, even on cached routes.
        output.append("ct mark & 0x20000000 == 0x20000000 drop")
        inbound.append("ct mark & 0x20000000 == 0x20000000 drop")
    if index is not None:
        family = "" if guard.ipv6 else "meta nfproto ipv4 "
        output.append(f"{family}oif {index} accept")
        dns_output.append(f"{family}oif {index} accept")
        inbound.append(f"{family}iif {index} accept")
        forward.extend(
            (
                f'{family}meta iifkind "bridge" oif {index} accept',
                f'{family}iif {index} meta oifkind "bridge" ct state established,related accept',
            )
        )
        nat.append(f'{family}meta iifkind "bridge" oif {index} masquerade')
    # Physical and mesh exceptions must never carry generic DNS queries.
    output.extend(DNS_DROPS)
    dns_output.extend(DNS_DROPS)
    if guard.tailscale:
        for proto, net in zip(("ip", "ip6"), TAIL_NETWORKS, strict=True):
            output.append(f'oifname "tailscale0" {proto} daddr {net} accept')
            inbound.append(f'iifname "tailscale0" {proto} saddr {net} accept')
        transport = f"oifname {devices} meta skuid 0 meta mark & 0xff0000 == 0x80000"
        output.extend(
            f"{transport} {kind} ct mark set ct mark | 0x40000000 accept"
            for kind in ("meta l4proto udp", "tcp dport 443")
        )
    for device, net in guard.local:
        proto = "ip6" if ":" in net else "ip"
        output.append(f'oifname "{device}" {proto} daddr {net} accept')
        inbound.append(f'iifname "{device}" {proto} saddr {net} accept')
        # Same-bridge traffic may also traverse the IP hooks with br_netfilter.
        forward.append(
            f'iifname "{device}" oifname "{device}" meta iifkind "bridge" '
            f"{proto} daddr {net} accept"
        )
    output.extend(
        (
            f"oifname {devices} ip daddr 255.255.255.255 udp sport 68 udp dport 67 accept",
            f"oifname {devices} ip6 daddr ff02::1:2 udp sport 546 udp dport 547 accept",
            (
                f"oifname {devices} ip6 hoplimit 255 icmpv6 type "
                "{ nd-router-solicit, nd-neighbor-solicit, nd-neighbor-advert } accept"
            ),
        )
    )
    inbound.extend(
        (
            f"iifname {devices} udp sport 67 udp dport 68 accept",
            f"iifname {devices} udp sport 547 udp dport 546 accept",
            f"iifname {devices} ct direction reply drop",
        )
    )
    return {
        "host_output": output,
        "host_input": inbound,
        "bridge_forward": forward,
        "bridge_post": nat,
        "dns_output": dns_output,
        **public_admin,
    }


def _ownership(token: str) -> str:
    if not TOKEN.fullmatch(token):
        raise ValueError("Invalid main VPN token")
    return "owner_" + token


def _table(name: str) -> list[dict[str, Any]] | None:
    return main_network.nft_objects(["-n", "list", "table", "inet", name])


def _owned(objects: list[dict[str, Any]] | None, token: str) -> bool:
    return any(item.get("chain", {}).get("name") == _ownership(token) for item in objects or ())


def _owned_tables(token: str) -> list[str]:
    objects = main_network.nft_objects(["list", "tables"])
    if objects is None:
        raise VpnError("Main VPN firewall ownership could not be checked.")
    present = {
        item["table"].get("name")
        for item in objects
        if item.get("table", {}).get("family") == "inet"
    }
    owned = []
    for name in (TABLE, DNS_TABLE):
        if name not in present:
            continue
        if not _owned(_table(name), token):
            raise VpnError("A main VPN firewall table is owned by another configuration.")
        owned.append(name)
    return owned


def _create_tables(guard: Guard, token: str, index: int | None) -> list[str]:
    commands = []
    for name in (TABLE, DNS_TABLE):
        commands.extend((f"create table inet {name}", f"add chain inet {name} {_ownership(token)}"))
    for chain, rules in _rules(guard, index).items():
        name = DNS_TABLE if chain == "dns_output" else TABLE
        kind, hook, priority, policy = _hook(guard, chain)
        commands.append(
            f"add chain inet {name} {chain} "
            f"{{ type {kind} hook {hook} priority {priority}; policy {policy}; }}"
        )
        commands.extend(f"add rule inet {name} {chain} {rule}" for rule in rules)
    return commands


def _hook(guard: Guard, chain: str) -> tuple[str, str, int, str]:
    kind, hook, priority, policy = HOOKS[chain]
    return kind, hook, priority, "accept" if guard.passthrough else policy


def firewall(guard: Guard, token: str, index: int | None = None) -> None:
    """Replace the app tables in a single nft transaction."""
    commands = [f"delete table inet {name}" for name in _owned_tables(token)]
    commands.extend(_create_tables(guard, token, index))
    run(["nft", "-f", "-"], data=("\n".join(commands) + "\n").encode("ascii"))
    if not protected(guard, token, index):
        raise VpnError("Main VPN firewall could not be verified.")


def _reference(guard: Guard, token: str, index: int | None) -> list[dict[str, Any]]:
    # Let the same nft/kernel pair compile and list the intended rules. Never
    # install a second policy in the host namespace or trust a live snapshot.
    script = "nft -f - && exec nft -jn list ruleset"
    batch = "\n".join(_create_tables(guard, token, index)) + "\n"
    result = run(["unshare", "--net", "sh", "-c", script], data=batch.encode("ascii"))
    if result.stderr:
        raise ValueError("Unexpected nft diagnostic")
    entries = json.loads(result.stdout)["nftables"]
    if not isinstance(entries, list):
        raise TypeError("Invalid nft reference")
    return entries


def _canonical(value: Any) -> Any:
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    if isinstance(value, dict):
        # Only anonymous set membership is unordered, never rules or expressions.
        if set(value) == {"set"} and isinstance(value["set"], list):
            return {"set": sorted((_canonical(v) for v in value["set"]), key=str)}
        return {key: _canonical(item) for key, item in value.items()}
    return value


def _policy_objects(objects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    policy = []
    for entry in objects:
        if not isinstance(entry, dict) or len(entry) != 1:
            raise ValueError("Invalid nft object")
        ((kind, body),) = entry.items()
        if kind == "metainfo":
            continue
        if kind not in {"table", "chain", "rule"} or not isinstance(body, dict):
            raise ValueError("Unexpected nft object")
        fields = {k: v for k, v in body.items() if k not in {"handle", "comment"}}
        if kind == "rule":
            if not isinstance(body["expr"], list) or not all(
                isinstance(expr, dict) and len(expr) == 1 for expr in body["expr"]
            ):
                raise ValueError("Invalid rule expressions")
            fields["expr"] = [_canonical(expr) for expr in body["expr"] if set(expr) != {"counter"}]
            if not fields["expr"]:
                raise ValueError("Missing rule expressions")
        policy.append({kind: fields})
    return policy


def _live_policy(objects: list[dict[str, Any]], index: int | None) -> list[dict[str, Any]]:
    policy = _policy_objects(objects)
    if index is None:
        return policy
    # nft JSON resolves iif/oif in the live namespace even with -n. The
    # reference namespace has no tunnel, so it prints the numeric index.
    for entry in policy:
        for expr in entry.get("rule", {}).get("expr", []):
            match = expr.get("match")
            if not isinstance(match, dict) or match.get("left") not in (
                {"meta": {"key": "iif"}},
                {"meta": {"key": "oif"}},
            ):
                continue
            if match["right"] != DEVICE or socket.if_nametoindex(DEVICE) != index:
                raise ValueError("Unexpected main VPN interface binding")
            match["right"] = str(index)
    return policy


def protected(guard: Guard, token: str, index: int | None) -> bool:
    try:
        objects = []
        for name in (TABLE, DNS_TABLE):
            items = _table(name)
            if not items or not _owned(items, token):
                return False
            objects.extend(items)
        chains = {item["chain"]["name"]: item["chain"] for item in objects if "chain" in item}
        for name, rules in _rules(guard, index).items():
            chain = chains[name]
            if tuple(chain[key] for key in ("type", "hook", "prio", "policy")) != _hook(
                guard, name
            ):
                return False
            if sum(item.get("rule", {}).get("chain") == name for item in objects) != len(rules):
                return False
        expected = _reference(guard, token, index)
        return _live_policy(objects, index) == _policy_objects(expected)
    except (VpnError, OSError, AttributeError, KeyError, TypeError, ValueError):
        return False


def _devices(token: str) -> tuple[dict[str, Any] | None, str | None]:
    temporary = "vpm" + _ownership(token)[-12:]
    rows = main_network.rows(["ip", "-j", "-d", "link", "show"])
    if rows is None:
        raise VpnError("Main VPN interface could not be inspected.")
    by_name = {row.get("ifname"): row for row in rows}
    link = by_name.get(DEVICE)
    if link is not None and link.get("ifalias") != "vpn-manager-" + token:
        raise VpnError("The main VPN interface name is occupied.")
    return link, temporary if temporary in by_name else None


def index(token: str, *, up_only: bool = True) -> int | None:
    link, _ = _devices(token)
    if link is not None and (not up_only or "UP" in link.get("flags", ())):
        return link["ifindex"]
    return None


def _delete_devices(token: str) -> None:
    link, temporary = _devices(token)
    if link is not None:
        run(["ip", "link", "delete", "dev", DEVICE])
    if temporary is not None:
        run(["ip", "link", "delete", "dev", temporary])


def _owned_rule(row: dict[str, Any], rule: tuple[str, ...]) -> bool:
    priority = int(rule[1])
    if row.get("priority") != priority or row.get("src") != "all":
        return False
    fields = {
        key: value for key, value in row.items() if key not in {"priority", "src", "protocol"}
    }
    protocol = row.get("protocol", "unspec")
    if priority == 32762:
        return fields == {"action": "unreachable"} and protocol == ROUTE_PROTOCOL
    if priority in DNS_ROUTE_RULES:
        number, port, action = DNS_ROUTE_RULES[priority]
        ipproto = str(fields.pop("ipproto", "")).removeprefix("ipproto-")
        verdict = (
            {"action": "unreachable"} if action == ("unreachable",) else {"table": ROUTE_TABLE}
        )
        return (
            protocol == ROUTE_PROTOCOL
            and ipproto in (IP_PROTOCOL_NAMES[number], str(number))
            and fields
            == {
                "iif": "lo",
                "dport": port,
                **verdict,
            }
        )
    if fields.get("iif_detached", True) is None:
        del fields["iif_detached"]
    expected = {
        32756: {"iif": "lo", "table": LAN_TABLE},
        32757: {"iif": DEVICE, "table": BRIDGE_TABLE},
        5100: {"table": "main", "fwmark": wireguard.TRANSPORT_MARK},
        32760: {"table": "main", "suppress_prefixlen": 0},
        32761: {"table": ROUTE_TABLE},
    }
    return protocol in (ROUTE_PROTOCOL, "unspec") and fields == expected[priority]


def _policy(*, remove: bool = False) -> None:
    for family in FAMILIES:
        rules = main_network.rows(["ip", "-j", "-d", family, "rule", "show"])
        if rules is None:
            raise VpnError("Main VPN policy routing could not be inspected.")
        for rule in (*ROUTE_RULES, LEGACY_RULE):
            candidates = [row for row in rules if row.get("priority") == int(rule[1])]
            owned = [row for row in candidates if _owned_rule(row, rule)]
            removing = remove or rule == LEGACY_RULE
            if removing and not owned:
                continue
            if candidates and (len(candidates) != 1 or len(owned) != 1):
                raise VpnError("Main VPN routing priority is occupied.")
            if removing:
                args = (
                    ["protocol", ROUTE_PROTOCOL]
                    if owned[0].get("protocol") == ROUTE_PROTOCOL
                    else []
                )
                run(["ip", family, "rule", "del", *rule, *args])
            elif not owned:
                run(["ip", family, "rule", "add", *rule, "protocol", ROUTE_PROTOCOL])


def public_admin_route_present() -> bool:
    rows = main_network.rows(["ip", "-j", "-d", "-4", "rule", "show"])
    if rows is None:
        raise VpnError("Public admin routing could not be inspected.")
    candidates = [row for row in rows if row.get("priority") == PUBLIC_ADMIN_PREF]
    expected = {
        "priority": PUBLIC_ADMIN_PREF,
        "src": "all",
        "iif": "lo",
        "table": "main",
        "protocol": ROUTE_PROTOCOL,
        "fwmark": PUBLIC_ADMIN_MARK,
        "fwmask": PUBLIC_ADMIN_MARK,
    }
    if candidates and candidates != [expected]:
        raise VpnError("Public admin routing priority is occupied.")
    return bool(candidates)


def public_admin_route(enabled: bool) -> None:
    if public_admin_route_present() != enabled:
        action = "add" if enabled else "del"
        run(["ip", "-4", "rule", action, *PUBLIC_ADMIN_RULE, "protocol", ROUTE_PROTOCOL])


def _boot_gateways(guard: Guard, *, remove: bool = False) -> None:
    # Before the LAN table exists, the kernel validates a gateway with a
    # lookup bound to the uplink. Permit only that device's saved LAN prefix,
    # and suppress broader routes so a missing prefix cannot use a default.
    priority = "32758"
    for family in FAMILIES:
        known = {
            (dev, net)
            for dev, net in guard.local
            if dev in guard.uplinks and ip_network(net).version == int(family[-1])
        }
        rows = main_network.rows(["ip", "-j", "-d", family, "rule", "show"])
        if rows is None:
            raise VpnError("Cannot inspect main VPN boot gateway rules.")
        installed = set()
        for row in rows:
            if row.get("priority") != int(priority):
                continue
            try:
                dest = row["dst"]
                network = str(ip_network((dest, row["dstlen"]) if "dstlen" in row else dest))
            except (KeyError, TypeError, ValueError):
                raise VpnError("Main VPN boot gateway priority is occupied.") from None
            pair = row.get("oif"), network
            if (
                pair not in known
                or row.get("src") != "all"
                or row.get("iif") != "lo"
                or row.get("table") != "main"
                or row.get("protocol") != ROUTE_PROTOCOL
                or row.get("suppress_prefixlen") != ip_network(network).prefixlen - 1
                or row.keys()
                - {
                    "src",
                    "iif",
                    "priority",
                    "table",
                    "protocol",
                    "oif",
                    "oif_detached",
                    "dst",
                    "dstlen",
                    "suppress_prefixlen",
                }
                or pair in installed
            ):
                raise VpnError("Main VPN boot gateway priority is occupied.")
            installed.add(pair)
        for device, network in sorted(installed if remove else known - installed):
            run(
                [
                    "ip",
                    family,
                    "rule",
                    "del" if remove else "add",
                    "pref",
                    priority,
                    "iif",
                    "lo",
                    "oif",
                    device,
                    "to",
                    network,
                    "lookup",
                    "main",
                    "suppress_prefixlength",
                    str(ip_network(network).prefixlen - 1),
                    "protocol",
                    ROUTE_PROTOCOL,
                ]
            )


def _route_rows(family: str, table: str) -> list[dict[str, Any]]:
    rows = main_network.rows(["ip", "-j", family, "route", "show", "table", "all"])
    if rows is None:
        raise VpnError("Cannot inspect main VPN routes.")
    return [row for row in rows if str(row.get("table")) == table]


def _link_routes(
    family: str,
    table: str,
    known: set[tuple[str, str]],
    desired: set[tuple[str, str]],
) -> None:
    installed = set()
    for row in _route_rows(family, table):
        try:
            pair = str(ip_network(row["dst"])), row.get("dev")
        except (KeyError, TypeError, ValueError):
            raise VpnError("Main VPN local route table is occupied.") from None
        if (
            pair not in known
            or row.get("protocol") != ROUTE_PROTOCOL
            or row.get("type", "unicast") != "unicast"
            or row.get("metric") != APP_ROUTE_METRIC
            or row.keys() & {"gateway", "via", "multipath", "nexthops", "nhid", "encap"}
        ):
            raise VpnError("Main VPN local route table is occupied.")
        installed.add(pair)
    for action, changes in (("del", installed - desired), ("add", desired - installed)):
        for network, device in sorted(changes):
            run(
                [
                    "ip",
                    family,
                    "route",
                    action,
                    network,
                    "dev",
                    device,
                    "scope",
                    "link",
                    "table",
                    table,
                    "proto",
                    ROUTE_PROTOCOL,
                    "metric",
                    str(APP_ROUTE_METRIC),
                ]
            )


def _local_policy(before: Guard, after: Guard, *, remove: bool = False) -> None:
    # A later change in the host's main table must not redirect a LAN exception.
    links = main_network.host_links()
    if links is None:
        raise VpnError("Cannot inspect main VPN local interfaces.")
    for family in FAMILIES:
        known = {
            (net, dev) for dev, net in before.local if ip_network(net).version == int(family[-1])
        }
        lan = {(net, dev) for dev, net in after.local if ip_network(net).version == int(family[-1])}
        known.update(lan)
        if after.passthrough:
            lan.clear()
        if family == "-4":
            known.update((peer + "/32", name) for name, peer in before.app_links())
            peers = {(peer + "/32", name) for name, peer in after.app_links()}
            known.update(peers)
            lan.update(peers)
        bridges = {pair for pair in lan if links.get(pair[1]) == "bridge"}
        # Multiple links may have the same IPv6 link-local prefix. An unbound
        # lookup cannot select a trusted link in that case.
        available = {pair for pair in lan if pair[1] in links}
        local = {pair for pair in available if sum(item[0] == pair[0] for item in available) == 1}
        _link_routes(family, LAN_TABLE, known, local if not remove else set())
        _link_routes(family, BRIDGE_TABLE, known, bridges if not remove else set())


def _discard_device(token: str, *, remove: bool = False) -> None:
    # Loose reverse-path validation still needs a unicast route to the remote
    # peer when the tunnel is down. The dummy device discards outbound traffic.
    device = "vps" + _ownership(token)[-12:]
    links = main_network.host_links()
    if links is None or (device in links and links[device] != "dummy"):
        raise VpnError("Main VPN discard interface could not be verified.")
    if remove:
        if device in links:
            run(["ip", "link", "delete", "dev", device])
        return
    if device not in links:
        run(["ip", "link", "add", "name", device, "type", "dummy"])
    run(["ip", "link", "set", "dev", device, "addrgenmode", "none", "up"])
    for family in FAMILIES:
        existing = [
            row
            for row in _route_rows(family, ROUTE_TABLE)
            if row.get("dst") == "default" and row.get("metric") == DISCARD_METRIC
        ]
        if not existing:
            run(
                [
                    "ip",
                    family,
                    "route",
                    "add",
                    "default",
                    "dev",
                    device,
                    "table",
                    ROUTE_TABLE,
                    "proto",
                    ROUTE_PROTOCOL,
                    "metric",
                    str(DISCARD_METRIC),
                ]
            )
        elif len(existing) != 1 or (
            existing[0].get("dev") != device
            or existing[0].get("protocol") != ROUTE_PROTOCOL
            or existing[0].keys() & {"gateway", "via", "multipath", "nexthops", "nhid", "encap"}
        ):
            raise VpnError("Main VPN discard route is occupied.")


def _selectors(guard: Guard) -> set[tuple[str, str, str]]:
    selectors = {("lo", net, "main") for net in guard.destinations}
    for name, peer in guard.app_links():
        selectors.add((name, "all", "main"))
        selectors.update((dev, peer + "/32", LAN_TABLE) for dev in guard.uplinks)
    return selectors


def _installed() -> dict[tuple[str, str, str], str]:
    rows = main_network.rows(["ip", "-j", "-d", "-4", "rule", "show"])
    if rows is None:
        raise VpnError("Cannot inspect Direct routing.")
    result = {}
    for row in rows:
        if row.get("priority") != 32759:
            continue
        protocol = str(row.get("protocol"))
        if (
            row.get("src") != "all"
            or row.get("table") not in ("main", LAN_TABLE)
            or protocol not in (ROUTE_PROTOCOL, "242")
            or "iif" not in row
            or row.keys() - {"src", "priority", "table", "protocol", "iif", "dst", "dstlen"}
        ):
            raise VpnError("Direct routing priority is occupied.")
        target = "all"
        if "dst" in row:
            try:
                destination = (row["dst"], row["dstlen"]) if "dstlen" in row else row["dst"]
                target = str(ip_network(destination))
            except (TypeError, ValueError):
                raise VpnError("Invalid Direct policy route.") from None
        pair = row["iif"], target, row["table"]
        if pair in result:
            raise VpnError("Duplicate Direct route.")
        result[pair] = protocol
    return result


def direct_routes(before: Guard, after: Guard) -> None:
    """Use iif lo for local sockets only. Never divert forwarded Docker traffic."""
    known = _selectors(before) | _selectors(after)
    if not known:
        return
    installed = _installed()
    if not installed.keys() <= known:
        raise VpnError("Unexpected Direct routing policy.")
    desired = _selectors(after)
    if before.app_links() != after.app_links():
        _local_policy(before, after)
    for action, changes in (
        ("del", installed.keys() - desired),
        ("add", desired - installed.keys()),
    ):
        for device, target, table in sorted(changes):
            protocol = installed[(device, target, table)] if action == "del" else ROUTE_PROTOCOL
            run(
                [
                    "ip",
                    "-4",
                    "rule",
                    action,
                    "pref",
                    "32759",
                    "iif",
                    device,
                    "to",
                    target,
                    "lookup",
                    table,
                    "protocol",
                    protocol,
                ]
            )
    if _installed().keys() != desired:
        raise VpnError("Direct routing verification failed.")


def routes_match(guard: Guard) -> bool:
    try:
        if guard.passthrough:
            if public_admin_route_present() or not _main_rules_absent():
                return False
        elif guard.public_replies and not public_admin_route_present():
            return False
        if not _selectors(guard) and not guard.track_direct:
            return True
        return _installed().keys() == _selectors(guard)
    except (VpnError, ValueError):
        return False


def _main_rules_absent() -> bool:
    for family in FAMILIES:
        rows = main_network.rows(["ip", "-j", "-d", family, "rule", "show"])
        if rows is None or any(
            row.get("priority") == int(rule[1]) and _owned_rule(row, rule)
            for row in rows
            for rule in (*ROUTE_RULES, LEGACY_RULE)
        ):
            return False
    return True


def local_policy(guard: Guard) -> None:
    """Pin LAN and bridge routes after their links are available."""
    _local_policy(guard, guard)
    _boot_gateways(guard, remove=True)


def arm(
    guard: Guard,
    token: str,
    index: int | None = None,
    *,
    before_network: bool = False,
) -> None:
    """Install the guard and prevent a fall-through to the physical default route."""
    if guard.passthrough:
        raise ValueError("Expected a blocking VPN policy")
    firewall(guard, token, index)
    if before_network:
        _boot_gateways(guard)
    else:
        local_policy(guard)
    _discard_device(token)
    _policy()
    if guard.public_replies:
        public_admin_route(True)
    direct_routes(guard, guard)


def connect(guard: Guard, token: str, settings: WireGuardConfig, endpoint: str) -> None:
    if any(_devices(token)):
        raise VpnError("The main VPN interface is already configured.")
    if not protected(guard, token, None):
        raise VpnError("Main VPN firewall must be in place before opening the tunnel.")
    # ip link add does not reliably apply aliases. The token also identifies an interrupted link.
    temporary = "vpm" + token[-12:]
    run(["ip", "link", "add", "name", temporary, "type", "wireguard"])
    run(["ip", "link", "set", "dev", temporary, "alias", "vpn-manager-" + token])
    run(["ip", "link", "set", "dev", temporary, "name", DEVICE])
    link, _ = _devices(token)
    if link is None or type(link.get("ifindex")) is not int:
        raise VpnError("The main VPN interface could not be verified.")
    run(
        ["wg", "setconf", DEVICE, "/dev/stdin"],
        data=settings.setconf(endpoint, fwmark=wireguard.TRANSPORT_MARK),
    )
    run(["ip", "link", "set", "dev", DEVICE, "addrgenmode", "none"])
    if settings.mtu:
        run(["ip", "link", "set", "dev", DEVICE, "mtu", str(settings.mtu)])
    for address in settings.addresses:
        if ":" not in address or settings.has_ipv6:
            run(["ip", "address", "add", address, "dev", DEVICE, "noprefixroute"])
    # Only the app-owned interface is touched. Strict filtering would reject inner VPN traffic.
    run(["sysctl", "-q", "-w", f"net.ipv4.conf.{DEVICE}.rp_filter=2"])
    run(["ip", "link", "set", "dev", DEVICE, "up"])
    arm(guard, token, link["ifindex"])
    for family in FAMILIES if settings.has_ipv6 else ("-4",):
        run(["ip", family, "route", "add", "default", "dev", DEVICE, "table", ROUTE_TABLE])
    run(["resolvectl", "dns", DEVICE, *settings.nameservers])
    run(["resolvectl", "domain", DEVICE, "~."])
    run(["resolvectl", "default-route", DEVICE, "yes"])


def disconnect(guard: Guard, token: str) -> None:
    # Restore the closed policy before removing the tunnel, even if its table vanished.
    arm(guard, token)
    _delete_devices(token)


def open_default(guard: Guard, token: str) -> None:
    """Restore ordinary routing while retaining the filter around Direct app links."""
    if not guard.passthrough:
        raise ValueError("Expected a default network policy")
    if any(_devices(token)):
        disconnect(replace(guard, passthrough=False), token)
    public_admin_route(False)
    _policy(remove=True)
    _boot_gateways(guard, remove=True)
    _discard_device(token, remove=True)
    _local_policy(guard, guard)
    direct_routes(guard, guard)
    firewall(guard, token)
    if not routes_match(guard) or any(_devices(token)):
        raise VpnError("Default network restoration could not be verified.")


def release(guard: Guard, token: str) -> None:
    owned = _owned_tables(token)
    if guard.public_replies:
        public_admin_route(False)
    _delete_devices(token)
    _policy(remove=True)
    _boot_gateways(guard, remove=True)
    _local_policy(guard, guard, remove=True)
    _discard_device(token, remove=True)
    if owned:
        batch = "\n".join(f"delete table inet {name}" for name in owned) + "\n"
        run(["nft", "-f", "-"], data=batch.encode("ascii"))
