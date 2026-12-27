from dataclasses import dataclass
from typing import Any

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.linux import inspection, main_guard, main_network, namespace, systemd, wireguard
from vpn_manager.linux.commands import run
from vpn_manager.services import connections, exclusions, public_admin, recovery
from vpn_manager.services.profiles import Profile, ProfileStore, resource_name

BLOCKERS = {
    "host_routes": {
        "conflict": "Conflicting host routes or policy rules.",
        "gateway_unsupported": "The default gateway must use a connected private LAN on its uplink.",
        "unknown": "Host routes or policy rules could not be verified.",
    },
    "endpoint": {
        "conflict": "The WireGuard endpoint uses a different route from the default uplink.",
        "unknown": "The WireGuard endpoint route could not be verified.",
    },
    "dns": {
        "unknown": "Host DNS settings could not be read.",
        "unconfigured": "Host DNS has no configured resolver.",
    },
    "firewall": {
        "unknown": "Host firewall tables or service could not be checked.",
        "service_unsupported": "A startable or active nftables.service is unsupported.",
        "conflict": "A VPN Manager table already exists in the host firewall.",
        "unverified": "Compatibility with existing host firewall tables is unknown.",
    },
    "firewall_rules": {
        "unknown": "Host firewall rules could not be checked.",
        "conflict": "A VPN Manager table already exists in the host firewall.",
        "unverified": "Compatibility with existing host firewall tables is unknown.",
    },
    "links": {
        "unknown": "Host interfaces and bridges could not be checked.",
        "conflict": "An existing tunnel or VRF may affect host routing.",
    },
    "ssh": {
        "unknown": "SSH and remote desktop access could not be checked.",
        "in_use": "An SSH or remote desktop connection needs a verified return path.",
    },
    "tailscale": {
        "unknown": "Tailscale state could not be checked.",
        "detected": "Tailscale needs a verified route and firewall policy.",
    },
}


@dataclass(frozen=True)
class Host:
    checks: dict[str, str]
    uplinks: tuple[str | None, str | None]
    links: dict[str, str] | None
    tailscale: bool
    local: tuple[tuple[str, str], ...] = ()


def inspect(profile: Profile, *, preview: bool = False) -> Host:
    links = main_network.host_links()
    if links is not None and main_guard.DEVICE in links:
        raise VpnError("The main VPN interface name is already in use.")
    tail_state = main_network.tailscale_state(links)
    tailscale = tail_state == "mesh"
    local = main_guard.local_routes() if links else ()
    trusted = tuple(network for _, network in local)
    if tailscale:
        trusted += main_guard.TAIL_NETWORKS
    wireguard = profile.wireguard
    tunnel_addresses = (*wireguard.addresses, *wireguard.nameservers)
    ipv4, uplink_v4 = main_network.routing("-4", tunnel_addresses, tailscale=tailscale)
    ipv6, uplink_v6 = main_network.routing("-6", tunnel_addresses, tailscale=tailscale)
    if "conflict" in (ipv4, ipv6):
        routes = "conflict"
    elif "gateway_unsupported" in (ipv4, ipv6):
        routes = "gateway_unsupported"
    elif "unknown" in (ipv4, ipv6):
        routes = "unknown"
    else:
        routes = "standard"
    tunnels = {"wireguard", "tun", "vrf", "vti", "vti6"}
    link_state = "unknown" if links is None else "observed"
    if links is not None and any(
        kind in tunnels for name, kind in links.items() if name != "tailscale0" or not tailscale
    ):
        link_state = "conflict"
    firewall = main_network.nftables_service_state()
    checks = {
        "host_routes": routes,
        "endpoint": main_network.endpoint_state(wireguard.endpoint_host, uplink_v4, uplink_v6),
        "dns": inspection.dns_state(),
        "firewall": main_network.firewall_rules_state() if firewall == "compatible" else firewall,
        "links": link_state,
        "ssh": main_network.admin_access(trusted, tailscale=tailscale),
        "tailscale": tail_state,
    }
    if preview and firewall != "compatible":
        checks["firewall_rules"] = main_network.firewall_rules_state()
    return Host(checks, (uplink_v4, uplink_v6), links, tailscale, local)


def blockers(checks: dict[str, str]) -> list[dict[str, str]]:
    return [
        {"check": check, "state": state, "message": BLOCKERS[check][state]}
        for check, state in checks.items()
        if state in BLOCKERS[check]
    ]


def candidate(name: str, store: ProfileStore) -> Profile:
    profile = store.get(name)
    if profile.port is not None:
        raise InputError("Choose a profile without a SOCKS5 port.")
    if any(item.replacement_pending for item in store.list()):
        raise BusyError("A profile replacement is pending. Review local recovery.")
    device = resource_name(profile.name)
    if namespace.resources_present(device) or connections.requested(profile.name):
        raise VpnError("The selected profile already has network resources or a marker.")
    return profile


def require_resolved_stub() -> None:
    try:
        resolver = inspection.RESOLVER_FILE.read_text(encoding="ascii")
    except (OSError, UnicodeError):
        resolver = ""
    servers = [
        parts[1:]
        for line in resolver.splitlines()
        if (parts := line.split()) and parts[0] == "nameserver"
    ]
    if servers != [["127.0.0.53"]] or (
        systemd.service_state("systemd-resolved.service") != "active"
    ):
        raise VpnError("Main VPN requires the systemd-resolved local stub.")


def verify_proxy_transport(profiles: list[Profile]) -> None:
    for profile in profiles:
        name = resource_name(profile.name)
        if not namespace.namespace_exists(name):
            continue
        result = run(["ip", "netns", "exec", name, "wg", "show", name, "fwmark"])
        if result.stdout.strip() != wireguard.TRANSPORT_MARK.encode("ascii"):
            raise VpnError(f"{profile.name} uses legacy WireGuard transport. Reconnect it first.")


def prepare_guard(profile: Profile, host: Host) -> main_guard.Guard:
    uplinks = tuple(sorted({device for device in host.uplinks if device}))
    if not uplinks:
        raise VpnError("Main VPN requires a verified physical uplink.")
    guard = main_guard.prepare(uplinks, tailscale=host.tailscale, ipv6=profile.wireguard.has_ipv6)
    mode = config.public_access_default()
    if mode == "automatic" and main_guard.public_admin_route_present():
        raise VpnError("Public Access routing is already configured.")
    return public_admin.with_mode(guard, mode)


def activation_warning(mode: str) -> str:
    warning = (
        "Kill Switch is Off on first activation. If the main VPN fails, internet traffic "
        f"can use your original public IP. {recovery.EMERGENCY_WARNING}"
    )
    if mode == "automatic":
        warning += " " + public_admin.AUTOMATIC_WARNING + " " + public_admin.WARNING
    return warning


def _impact(
    profile: Profile, checks: dict[str, str], links: dict[str, str] | None, proxy_count: int
) -> dict[str, str]:
    traffic = "Main tunnel, default network if the tunnel fails"
    bridge = "No host bridges detected"
    if links is None:
        bridge = "Bridge state unknown"
    elif "bridge" in links.values():
        bridge = traffic
    proxy = (
        f"Keep {proxy_count} SOCKS5 profile(s) isolated"
        if proxy_count
        else "No SOCKS5 profiles configured"
    )
    return {
        "host": traffic,
        "dns": "Use profile DNS through tunnel",
        "ipv6": (
            "Use tunnel IPv6"
            if profile.wireguard.has_ipv6
            else "Block internet IPv6 while connected"
        ),
        "docker_bridge": bridge,
        "ssh": {
            "unknown": "Access state unknown",
            "in_use": "Preserve access and verify return path",
            "listening": "Keep existing listeners and access",
            "preserved": "Keep LAN or Tailscale access",
            "not_detected": "No SSH or remote desktop detected",
        }[checks["ssh"]],
        "tailscale": {
            "unknown": "Access state unknown",
            "detected": "Preserve access and verify routes",
            "mesh": "Keep mesh traffic through Tailscale",
            "not_detected": "No service or interface detected",
        }[checks["tailscale"]],
        "proxy": proxy,
    }


def preview(name: str, store: ProfileStore) -> tuple[dict[str, Any], int]:
    """Build a hypothetical impact report. All observations are local and read-only."""
    from vpn_manager.services import main_vpn

    with (
        config.change_lock(config.LOCK_FILE, shared=True, create=False),
        recovery.preview_guard() as recovery_marker,
    ):
        if recovery_marker:
            raise BusyError("A recovery journal or test marker exists. Review local recovery.")
        main_vpn.require_unconfigured()
        profile = candidate(name, store)
        profiles = store.list()
        rules = exclusions.load()
        host = inspect(profile, preview=True)
        if host.links is not None and resource_name(profile.name) in host.links:
            raise VpnError("The selected profile interface name is already in use.")
        checks = host.checks.copy()
        reasons = blockers(checks)
        public_mode = config.public_access_default() or "disabled"
        prerequisites = {
            "recovery_boot": systemd.require_main_boot_guard,
            "dns_stub": require_resolved_stub,
            "proxy_transport": lambda: verify_proxy_transport(profiles),
            "private_key": lambda: connections.check_key_available(profile, main=True),
        }
        if checks["host_routes"] == "standard":
            prerequisites["guard"] = lambda: prepare_guard(profile, host)
        for check, observe in prerequisites.items():
            try:
                observe()
            except VpnError as error:
                checks[check] = "blocked"
                reasons.append({"check": check, "state": "blocked", "message": str(error)})
            else:
                checks[check] = "ready"
    warning = activation_warning(public_mode)
    endpoint = profile.wireguard.endpoint_host
    if checks["endpoint"] == "hostname":
        endpoint = None
        warning += " The hostname will be resolved and its route checked before activation."
    if destinations := rules.destinations():
        warning += f" {len(destinations)} saved Direct destination(s) will use your real IP."
        try:
            exclusions.check_profile(
                rules, profile, endpoint, host.local, tuple(dev for dev in host.uplinks if dev)
            )
        except InputError as error:
            reasons.append({"check": "direct", "state": "conflict", "message": str(error)})
    return {
        "profile": profile.name,
        "dry_run": True,
        "preview_state": "blocked" if reasons else "available",
        "impact": _impact(
            profile, host.checks, host.links, sum(item.port is not None for item in profiles)
        ),
        "checks": checks,
        "kill_switch": "on" if main_vpn.INITIAL_KILL_SWITCH else "off",
        "public_access": public_mode,
        "warning": warning,
        "reasons": reasons,
    }, int(bool(reasons))
