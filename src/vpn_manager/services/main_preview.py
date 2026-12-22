from typing import Any

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.linux import main_network, namespace
from vpn_manager.linux.inspection import dns_state
from vpn_manager.services import connections, recovery
from vpn_manager.services.profiles import Profile, ProfileStore, resource_name

BLOCKERS = {
    "host_routes": {
        "conflict": "Conflicting host routes or policy rules.",
        "unknown": "Host routes or policy rules could not be verified.",
    },
    "endpoint": {
        "hostname": "Endpoint routing needs DNS resolution. The preview skips DNS queries.",
        "conflict": "The WireGuard endpoint uses a different route from the default uplink.",
        "unknown": "The WireGuard endpoint route could not be verified.",
    },
    "dns": {
        "unknown": "Host DNS settings could not be read.",
        "unconfigured": "Host DNS has no configured resolver.",
    },
    "firewall": {
        "unknown": "Host firewall tables could not be checked.",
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


def _host_checks(profile: Profile, links: dict[str, str] | None) -> dict[str, str]:
    wireguard = profile.wireguard
    tunnel_addresses = (*wireguard.addresses, *wireguard.nameservers)
    ipv4, uplink_v4 = main_network.routing("-4", tunnel_addresses)
    ipv6, uplink_v6 = main_network.routing("-6", tunnel_addresses)
    if "conflict" in (ipv4, ipv6):
        routes = "conflict"
    elif "unknown" in (ipv4, ipv6):
        routes = "unknown"
    else:
        routes = "standard"
    tunnels = {"wireguard", "tun", "vrf", "vti", "vti6"}
    link_state = "unknown" if links is None else "observed"
    if links is not None and tunnels.intersection(links.values()):
        link_state = "conflict"
    return {
        "host_routes": routes,
        "endpoint": main_network.endpoint_state(wireguard.endpoint_host, uplink_v4, uplink_v6),
        "dns": dns_state(),
        "firewall": main_network.firewall_state(),
        "links": link_state,
        "ssh": main_network.admin_access(),
        "tailscale": main_network.tailscale_state(links),
    }


def _impact(
    profile: Profile, checks: dict[str, str], links: dict[str, str] | None, proxy_count: int
) -> dict[str, str]:
    bridge = "No host bridges detected"
    if links is None:
        bridge = "Bridge state unknown"
    elif "bridge" in links.values():
        bridge = "Main tunnel, blocked if down"
    proxy = (
        f"Keep {proxy_count} SOCKS5 profile(s) isolated" if proxy_count
        else "No SOCKS5 profiles configured"
    )
    return {
        "host": "Main tunnel, blocked if down",
        "dns": "Use profile DNS through tunnel",
        "ipv6": "Use tunnel IPv6" if profile.wireguard.has_ipv6 else "Block internet IPv6",
        "docker_bridge": bridge,
        "ssh": {
            "unknown": "Access state unknown",
            "in_use": "Preserve access and verify return path",
            "listening": "Keep existing listeners and access",
            "not_detected": "No SSH or remote desktop detected",
        }[checks["ssh"]],
        "tailscale": {
            "unknown": "Access state unknown",
            "detected": "Preserve access and verify routes",
            "not_detected": "No service or interface detected",
        }[checks["tailscale"]],
        "proxy": proxy,
    }


def preview(name: str, store: ProfileStore) -> tuple[dict[str, Any], int]:
    """Build a hypothetical impact report. All observations are local and read-only."""
    with config.change_lock(config.LOCK_FILE, shared=True, create=False):
        profile = store.get(name)
        if profile.port is not None:
            raise InputError("Choose a profile without a SOCKS5 port.")
        profiles = store.list()
        with recovery.preview_guard() as recovery_marker:
            if recovery_marker:
                raise BusyError("A recovery journal or test marker exists. Review local recovery.")
            if any(item.replacement_pending for item in profiles):
                raise BusyError("A profile replacement is pending. Review local recovery.")
            device = resource_name(profile.name)
            if namespace.resources_present(device) or connections.requested(profile.name):
                raise VpnError("The selected profile already has network resources or a marker.")
            links = main_network.host_links()
            if links is not None and device in links:
                raise VpnError("The selected profile interface name is already in use.")
            checks = _host_checks(profile, links)
    reasons = [
        {"check": check, "state": state, "message": BLOCKERS[check][state]}
        for check, state in checks.items() if state in BLOCKERS[check]
    ]
    return {
        "profile": profile.name,
        "dry_run": True,
        "preview_state": "blocked" if reasons else "available",
        "impact": _impact(profile, checks, links, sum(item.port is not None for item in profiles)),
        "checks": checks,
        "reasons": reasons,
    }, int(bool(reasons))
