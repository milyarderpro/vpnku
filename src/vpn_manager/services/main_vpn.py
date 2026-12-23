"""Lifecycle of the one host VPN and its independent kill switch."""

from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from ipaddress import ip_address
from pathlib import Path
from typing import Any

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.linux import main_guard, main_network, namespace, probes, systemd, wireguard
from vpn_manager.linux.commands import run
from vpn_manager.linux.inspection import RESOLVER_FILE
from vpn_manager.services import automatic, exclusions, main_preview, recovery
from vpn_manager.services.profiles import (
    Profile,
    ProfileStore,
    resource_name,
    validate_profile_name,
)


@dataclass(frozen=True)
class MainVPN:
    profile: str
    token: str
    endpoint: str
    guard: main_guard.Guard


def _path() -> Path:
    return config.STATE_DIR / "main.json"


def current() -> MainVPN | None:
    if not _path().exists():
        return None
    data = config.read_json(_path())
    try:
        guard = data["guard"]
        if not main_guard.TOKEN.fullmatch(data["token"]):
            raise ValueError
        return MainVPN(
            validate_profile_name(data["profile"]),
            data["token"],
            str(ip_address(data["endpoint"])),
            exclusions.policy(main_guard.Guard(
                tuple(guard["uplinks"]), tuple(tuple(entry) for entry in guard["local"]),
                guard["tailscale"], guard["ipv6"],
            ), exclusions.load()),
        )
    except (KeyError, TypeError, ValueError, InputError):
        raise VpnError("Main VPN state is invalid. Check the local console.") from None


def require(token: str | None = None) -> MainVPN:
    state = current()
    if state is None or token not in (None, state.token):
        raise InputError("Main VPN state does not match the requested operation.")
    return state


def _use_profile(state: MainVPN, profile: Profile) -> None:
    if profile.port is not None or profile.replacement_pending or (
        state.guard.ipv6 != profile.wireguard.has_ipv6
    ):
        raise VpnError("The configured main VPN profile has changed. Release protection first.")
    settings = profile.wireguard
    endpoint = wireguard.format_endpoint(state.endpoint, settings.endpoint_port)
    main_guard.connect(state.guard, state.token, settings, endpoint)


def _health(state: MainVPN, *, check_ip: bool) -> dict[str, Any]:
    interface = main_guard.index(state.token)
    binding = interface if interface is not None else main_guard.index(state.token, up_only=False)
    protected = main_guard.protected(state.guard, state.token, binding)
    protected = protected and main_guard.routes_match(state.guard)
    dns, public_ip = "not_checked", None
    if protected and interface is not None and check_ip:
        address = probes.lookup_main_probe(main_guard.DEVICE)
        dns = "passed" if address else "failed"
        if address:
            public_ip = probes.main_public_ip(main_guard.DEVICE, address)
    return {
        "profile": state.profile,
        "protection": "active" if protected else "unverified",
        "connection": "verified" if public_ip else ("unverified" if interface else "down"),
        "link_up": interface is not None,
        "dns_check": dns,
        "public_ip": public_ip,
        "checked_at": datetime.now(UTC).isoformat() if check_ip else None,
    }


def status(*, check_ip: bool = True) -> dict[str, Any] | None:
    state = current()
    return _health(state, check_ip=check_ip) if state else None


def verify(token: str) -> None:
    if _health(require(token), check_ip=True)["connection"] != "verified":
        raise VpnError("Main VPN DNS or public IP is unverified. Check the tunnel or roll back.")


def _verify_proxy_transport(profiles: list[Profile]) -> None:
    for profile in profiles:
        name = resource_name(profile.name)
        if not namespace.namespace_exists(name):
            continue
        result = run(["ip", "netns", "exec", name, "wg", "show", name, "fwmark"])
        if result.stdout.strip() != wireguard.TRANSPORT_MARK.encode("ascii"):
            raise VpnError(f"{profile.name} uses legacy WireGuard transport. Reconnect it first.")


def _resolved_ready() -> bool:
    try:
        resolver = RESOLVER_FILE.read_text(encoding="ascii")
    except (OSError, UnicodeError):
        return False
    servers = [parts[1:] for line in resolver.splitlines()
               if (parts := line.split()) and parts[0] == "nameserver"]
    return servers == [["127.0.0.53"]] and (
        systemd.service_state("systemd-resolved.service") == "active"
    )


def apply(name: str, store: ProfileStore) -> dict[str, Any]:
    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    with config.change_lock(config.LOCK_FILE):
        if current() is not None:
            raise BusyError("Main VPN protection is already configured.")
        profile = main_preview.candidate(name, store)
        host = main_preview.inspect(profile)
        if reasons := main_preview.blockers(host.checks):
            raise VpnError(reasons[0]["message"])
        systemd.require_main_boot_guard()
        if not _resolved_ready():
            raise VpnError("Main VPN requires the systemd-resolved local stub.")
        _verify_proxy_transport(store.list())
        guard = main_guard.prepare(tuple(sorted({dev for dev in host.uplinks if dev})),
                                   tailscale=host.tailscale, ipv6=profile.wireguard.has_ipv6)
        # Host DNS runs before the guard. Only the chosen numeric endpoint is used afterward.
        addresses = wireguard.endpoint_addresses(profile.wireguard.endpoint_host)
        endpoint = next((address for address in addresses
                         if main_network.endpoint_state(address, *host.uplinks) == "uplink"), None)
        if endpoint is None:
            raise VpnError("No WireGuard endpoint has a verified physical route.")

        rules = exclusions.load()
        exclusions.check_profile(rules, profile, endpoint, guard.local, guard.uplinks)
        guard = exclusions.policy(guard, rules)

        def activate(token: str) -> dict[str, Any]:
            automatic.begin(profile, "main")
            state = MainVPN(profile.name, token, endpoint, guard)
            config.write_json(_path(), asdict(state))
            main_guard.arm(guard, token)
            _use_profile(state, profile)
            report = _health(state, check_ip=True)
            if report["connection"] != "verified":
                raise VpnError("Main VPN DNS or public IP is unverified. Activation rolled back.")
            return {"main_vpn": report}

        return recovery.start_main(activate)


def profile_action(action: str, profile: Profile) -> dict[str, Any]:
    with recovery.main_operation():
        state = require()
        if profile.name != state.profile:
            raise InputError("This profile is not the main VPN.")
        if action == "down":
            automatic.pause(profile.name)
        else:
            automatic.begin(profile, "main")
        if action in {"down", "restart"}:
            main_guard.disconnect(state.guard, state.token)
        if action in {"up", "restart"} and main_guard.index(state.token) is None:
            try:
                _use_profile(state, profile)
            except (VpnError, OSError):
                main_guard.disconnect(state.guard, state.token)
                raise
        return {"main_vpn": _health(state, check_ip=action != "down")}


def automatic_health(state: MainVPN) -> tuple[bool, bool]:
    index = main_guard.index(state.token)
    if index is None:
        return False, False
    return True, (
        main_guard.protected(state.guard, state.token, index)
        and main_guard.routes_match(state.guard)
        and probes.lookup_main_probe(main_guard.DEVICE) is not None
    )


def reconnect(state: MainVPN, profile: Profile) -> None:
    # Honor the saved policy and numeric endpoint. Never start a new activation
    # transaction or release the guard on a reconnect failure.
    systemd.require_main_boot_guard()
    if main_network.nftables_service_state() != "compatible":
        raise VpnError("The main VPN firewall service is incompatible.")
    main_guard.disconnect(state.guard, state.token)
    try:
        _use_profile(state, profile)
    except (VpnError, OSError):
        main_guard.disconnect(state.guard, state.token)
        raise


def restore(token: str) -> None:
    """Undo an uncommitted activation, restoring the original underlay and DNS."""
    state = current()
    if state is None:
        return
    if state.token != token:
        raise VpnError("Main VPN state does not match the recovery journal.")
    if state.guard.app:
        exclusions.stop_app(state)
        state = require(token)
    main_guard.direct_routes(state.guard, replace(state.guard, destinations=()))
    main_guard.release(state.guard, state.token)
    _path().unlink(missing_ok=True)
    config.sync_directory(_path().parent)


def release() -> dict[str, Any]:
    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    with config.change_lock(config.LOCK_FILE), recovery.main_operation():
        state = require()
        restore(state.token)
    return {"main_vpn": {"profile": state.profile, "protection": "released", "connection": "down"},
            "warning": recovery.EMERGENCY_WARNING}


def boot() -> bool:
    with recovery.main_operation():
        state = current()
        if state is None:
            return False
        firewall = main_network.nftables_service_state()
        if reasons := main_preview.blockers({"firewall": firewall}):
            raise VpnError(reasons[0]["message"])
        main_guard.arm(
            state.guard, state.token, main_guard.index(state.token), before_network=True,
        )
        systemd.queue_main_lan()
        return True


def boot_lan() -> None:
    with recovery.main_operation():
        state = current()
        if state is not None:
            main_guard.local_policy(state.guard)
