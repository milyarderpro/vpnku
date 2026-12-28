"""Lifecycle of the one host VPN and its independent kill switch."""

from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from ipaddress import ip_address, ip_interface, ip_network
from pathlib import Path
from typing import Any

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, InvalidProfileError, ReconnectIssue, VpnError
from vpn_manager.linux import direct, main_guard, main_network, probes, systemd, wireguard
from vpn_manager.services import (
    automatic,
    connections,
    duplicate_ip,
    exclusions,
    main_preview,
    proxy,
    public_admin,
    recovery,
)
from vpn_manager.services.profiles import (
    Profile,
    ProfileStore,
    validate_profile_name,
)
from vpn_manager.wg_config import parse_wireguard, validate_public_key

INITIAL_KILL_SWITCH = False


@dataclass(frozen=True)
class MainVPN:
    profile: str
    token: str
    endpoint: str
    guard: main_guard.Guard
    desired_up: bool = True
    kill_switch: bool = True

    def __post_init__(self) -> None:
        if type(self.desired_up) is not bool or type(self.kill_switch) is not bool:
            raise ValueError("Invalid main VPN intent")


def _path() -> Path:
    return config.STATE_DIR / "main.json"


def save(state: MainVPN) -> None:
    config.write_json(_path(), asdict(state))


def current() -> MainVPN | None:
    if not _path().exists():
        return None
    state = _decode(config.read_json(_path()))
    return replace(state, guard=exclusions.policy(state.guard, exclusions.load()))


def _decode(data: dict[str, Any]) -> MainVPN:
    try:
        guard = data["guard"]
        grants = guard.get("public_admin", [])
        if isinstance(grants, tuple):
            # A synchronous rollback receives the in-memory snapshot before JSON round-tripping.
            grants = list(grants)
        if not main_guard.TOKEN.fullmatch(data["token"]):
            raise ValueError
        return MainVPN(
            validate_profile_name(data["profile"]),
            data["token"],
            str(ip_address(data["endpoint"])),
            main_guard.Guard(
                tuple(guard["uplinks"]),
                tuple(tuple(entry) for entry in guard["local"]),
                guard["tailscale"],
                guard["ipv6"],
                public_admin=main_guard.decode_public_admin(grants),
                track_public_admin=guard.get("track_public_admin", False),
                public_access_mode=guard.get("public_access_mode"),
                public_bindings=tuple(
                    tuple(binding) for binding in guard.get("public_bindings", ())
                ),
                passthrough=guard.get("passthrough", False),
            ),
            desired_up=data.get("desired_up", True),
            kill_switch=data.get("kill_switch", True),
        )
    except (KeyError, TypeError, ValueError, InputError):
        raise VpnError("Main VPN state is invalid. Check the local console.") from None


def require(token: str | None = None) -> MainVPN:
    state = current()
    if state is None or token not in (None, state.token):
        raise InputError("Main VPN state does not match the requested operation.")
    return state


def require_unconfigured() -> None:
    if current() is not None:
        raise BusyError("Main VPN protection is already configured.")


def _validate_profile(state: MainVPN, profile: Profile) -> None:
    if (
        profile.port is not None
        or profile.replacement_pending
        or (state.guard.ipv6 != profile.wireguard.has_ipv6)
    ):
        raise InvalidProfileError(
            "The configured main VPN profile has changed. Release protection first."
        )


def _use_profile(state: MainVPN, profile: Profile) -> None:
    _validate_profile(state, profile)
    settings = profile.wireguard
    endpoint = wireguard.format_endpoint(state.endpoint, settings.endpoint_port)
    with config.change_lock(connections.activation_lock()):
        connections.check_key_available(profile, main=True)
        main_guard.connect(state.guard, state.token, settings, endpoint)
        duplicate_ip.record_start(profile.name)


def _health(state: MainVPN, *, check_ip: bool) -> dict[str, Any]:
    interface = main_guard.index(state.token)
    binding = interface if interface is not None else main_guard.index(state.token, up_only=False)
    protected = main_guard.protected(state.guard, state.token, binding)
    protected = protected and main_guard.routes_match(state.guard)
    default = state.guard.passthrough and protected and binding is None
    guarded = protected and not state.guard.passthrough
    dns, public_ip = "not_checked", None
    if guarded and interface is not None and check_ip:
        address = probes.lookup_main_probe(main_guard.DEVICE)
        dns = "passed" if address else "failed"
        if address:
            public_ip = probes.main_public_ip(main_guard.DEVICE, address)
    return {
        "profile": state.profile,
        "protection": "active" if guarded else "default" if default else "unverified",
        "kill_switch": "on" if state.kill_switch else "off",
        "desired_up": state.desired_up,
        "connection": "verified" if public_ip else ("unverified" if interface else "down"),
        "link_up": interface is not None,
        "dns_check": dns,
        "public_ip": public_ip,
        "checked_at": datetime.now(UTC).isoformat() if check_ip else None,
        "public_access": state.guard.public_mode,
    }


def status(*, check_ip: bool = True) -> dict[str, Any] | None:
    state = current()
    return _health(state, check_ip=check_ip) if state else None


def verify(token: str) -> None:
    state = require(token)
    public_admin.verify_path(state.guard)
    if _health(state, check_ip=True)["connection"] != "verified":
        raise VpnError("Main VPN DNS or public IP is unverified. Check the tunnel or roll back.")


def apply(name: str, store: ProfileStore) -> dict[str, Any]:
    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    with config.change_lock(config.LOCK_FILE):
        require_unconfigured()
        profile = main_preview.candidate(name, store)
        host = main_preview.inspect(profile)
        if reasons := main_preview.blockers(host.checks):
            raise VpnError(reasons[0]["message"])
        systemd.require_main_boot_guard()
        main_preview.require_resolved_stub()
        main_preview.verify_proxy_transport(store.list())
        connections.check_key_available(profile, main=True)
        guard = main_preview.prepare_guard(profile, host)
        # Host DNS runs before the guard. Only the chosen numeric endpoint is used afterward.
        addresses = wireguard.endpoint_addresses(profile.wireguard.endpoint_host)
        endpoint = next(
            (
                address
                for address in addresses
                if main_network.endpoint_state(address, *host.uplinks) == "uplink"
            ),
            None,
        )
        if endpoint is None:
            raise VpnError("No WireGuard endpoint has a verified physical route.")

        rules = exclusions.load()
        exclusions.check_profile(rules, profile, endpoint, guard.local, guard.uplinks)
        guard = exclusions.policy(guard, rules)
        # Isolated proxy egress stays on its own WireGuard link. Sample it under
        # the change lock before starting the main VPN rollback timer.
        proxy_ips = proxy.active_proxy_ips(store, exclude=profile.name)

        def activate(token: str) -> dict[str, Any]:
            automatic.begin(profile, "main")
            state = MainVPN(profile.name, token, endpoint, guard, kill_switch=INITIAL_KILL_SWITCH)
            save(state)
            main_guard.arm(guard, token)
            _use_profile(state, profile)
            report = _health(state, check_ip=True)
            if report["connection"] != "verified":
                raise VpnError("Main VPN DNS or public IP is unverified. Activation rolled back.")
            proxy.hold_priority_duplicates(profile.name, report["public_ip"], proxy_ips)
            automatic.record_connection(profile.name)
            return {
                "main_vpn": report,
                "warning": main_preview.activation_warning(guard.public_mode),
            }

        return recovery.start_main(activate)


def _network(state: MainVPN, *, default: bool) -> MainVPN:
    return replace(state, guard=replace(state.guard, passthrough=default))


def _use_default(state: MainVPN) -> MainVPN:
    state = _network(state, default=True)
    main_guard.open_default(state.guard, state.token)
    save(state)
    return state


def _close(state: MainVPN) -> MainVPN:
    state = _network(state, default=False)
    main_guard.disconnect(state.guard, state.token)
    save(state)
    return state


def _verify_online(state: MainVPN, *, allow_unverified_ip: bool = False) -> dict[str, Any]:
    public_admin.verify_path(state.guard)
    report = _health(state, check_ip=True)
    tunnel_ip = report["public_ip"]
    host_ip = probes.host_public_ip() if tunnel_ip else None
    if (
        allow_unverified_ip
        and report["protection"] == "active"
        and report.get("dns_check") == "passed"
        and (not tunnel_ip or not host_ip)
    ):
        return {**report, "connection": "unverified", "public_ip": None}
    if report["connection"] != "verified" or host_ip != tunnel_ip:
        raise VpnError("Main VPN DNS or host IP could not be verified.")
    return report


def _require_protection() -> None:
    systemd.require_main_boot_guard()
    if main_network.nftables_service_state() != "compatible":
        raise InvalidProfileError("The main VPN firewall service is incompatible.")


def _snapshot(state: MainVPN, profile: Profile | None = None) -> dict[str, Any]:
    retry = automatic._state(state.profile)
    record = None
    if profile is not None:
        if profile.key_id is None:
            raise InvalidProfileError("Migrate the saved private key before changing this profile.")
        record = {
            "key_id": profile.key_id,
            "wireguard": profile.wireguard.without_private_key(),
            "port": None,
            "label": profile.label,
        }
    return {
        "state": asdict(state),
        "link_up": main_guard.index(state.token) is not None,
        "retry": asdict(retry) if retry else None,
        "profile": record,
    }


def prepare_change(
    state: MainVPN, previous: Profile, candidate: Profile, store: ProfileStore
) -> MainVPN:
    store.validate_conflicts(candidate)
    if candidate.port is not None:
        raise InputError("The main VPN cannot have a SOCKS5 port.")
    protected = [ip_network(net) for _, net in state.guard.local]
    if state.guard.tailscale:
        protected.extend(map(ip_network, main_guard.TAIL_NETWORKS))
    settings = candidate.wireguard
    for value in (*settings.addresses, *settings.nameservers):
        network = ip_interface(value).network
        if any(network.version == item.version and network.overlaps(item) for item in protected):
            raise InputError("The VPN address or DNS overlaps a protected network.")
    addresses = (
        (state.endpoint,)
        if previous.wireguard.endpoint_host == settings.endpoint_host
        else sorted(wireguard.endpoint_addresses(settings.endpoint_host))
    )
    endpoint = next(
        (
            address
            for address in addresses
            if any(
                main_network.endpoint_state(address, device, device, mark=wireguard.TRANSPORT_MARK)
                == "uplink"
                for device in state.guard.uplinks
            )
        ),
        None,
    )
    if endpoint is None:
        raise InputError("No endpoint has a verified physical route.")
    exclusions.check_profile(
        exclusions.load(), candidate, endpoint, state.guard.local, state.guard.uplinks
    )
    if main_guard.index(state.token) is not None:
        connections.check_key_available(candidate, main=True)
    return replace(state, endpoint=endpoint, guard=replace(state.guard, ipv6=settings.has_ipv6))


def replace_profile(
    store: ProfileStore, previous: Profile, candidate: Profile, state: MainVPN, updated: MainVPN
) -> dict[str, Any]:
    snapshot = _snapshot(state, previous)
    if snapshot["link_up"]:
        _require_protection()

    def apply(_: str) -> dict[str, Any]:
        if snapshot["link_up"]:
            _close(state)
        stored = store.save(candidate)
        save(updated)
        if snapshot["link_up"]:
            _use_profile(updated, stored)
            report = _verify_online(updated)
            automatic.begin(stored, "main")
            automatic.record_connection(stored.name)
        else:
            report = _health(updated, check_ip=False)
        return {**stored.public(), "main_vpn": report}

    try:
        return recovery.start_network({"main_update": snapshot}, apply, confirm=False)
    except VpnError as error:
        if not snapshot["link_up"] or recovery._read_pending() is not None:
            raise
        report = _health(require(state.token), check_ip=True)
        if report["connection"] == "verified":
            detail = "Previous VPN restored."
        elif report["protection"] == "default":
            detail = "Previous settings restored. Default network is in use."
        else:
            detail = "Previous settings restored. Check VPN protection and connectivity."
        raise type(error)(f"{error} {detail}") from None


def validate_snapshot(snapshot: dict[str, Any]) -> None:
    _decode(snapshot["state"])
    if type(snapshot["link_up"]) is not bool:
        raise ValueError("Invalid main VPN recovery state")
    if snapshot["retry"] is not None:
        automatic.Retry(**snapshot["retry"])
    record = snapshot["profile"]
    if record is not None and (
        not validate_public_key(record["key_id"])
        or record["port"] is not None
        or parse_wireguard(record["wireguard"].encode(), allow_missing_key=True).private_key
    ):
        raise ValueError("Invalid profile recovery state")


def restore_update(snapshot: dict[str, Any], *, reboot: bool) -> None:
    previous = _decode(snapshot["state"])
    state = require(previous.token)
    previous = replace(previous, guard=exclusions.policy(previous.guard, exclusions.load()))
    close = not reboot and (not state.guard.passthrough or not previous.guard.passthrough)
    try:
        if close:
            main_guard.disconnect(_network(state, default=False).guard, state.token)
    finally:
        record = snapshot["profile"]
        profile = ProfileStore().restore_snapshot(previous.profile, record) if record else None
        save(previous)
    if reboot:
        return
    retry = snapshot["retry"]
    automatic.restore_intent(previous.profile, automatic.Retry(**retry) if retry else None)
    if previous.guard.passthrough:
        _use_default(previous)
    elif snapshot["link_up"]:
        try:
            _use_profile(previous, profile or ProfileStore().get(previous.profile))
            if not automatic_health(previous).address:
                raise VpnError("Previous VPN is unavailable.")
        except (VpnError, OSError):
            if previous.kill_switch:
                _close(previous)
            else:
                _use_default(previous)


IP_WARNING = "The original public IP is used when the main VPN is disconnected."


def profile_action(action: str, profile: Profile, setting: str = "") -> dict[str, Any]:
    with recovery.main_operation():
        state = require()
        if profile.name != state.profile:
            raise InputError("This profile is not the main VPN.")
        if action == "down":
            automatic.pause(profile.name)
            state = replace(state, desired_up=False)
            save(state)
            return {"main_vpn": _health(_use_default(state), check_ip=False), "warning": IP_WARNING}
        if action == "kill-switch":
            if setting == "status":
                return {"main_vpn": _health(state, check_ip=False)}
            enabled = setting == "on"
            changed = replace(state, kill_switch=enabled)
            issue = automatic_health(state).issue if state.desired_up else None
            save(changed)
            if state.desired_up and enabled and state.guard.passthrough:
                changed = _close(changed)
            elif not enabled and issue in (ReconnectIssue.LINK, ReconnectIssue.PEER):
                changed = _use_default(changed)
            return {
                "main_vpn": _health(changed, check_ip=False),
                **({} if enabled else {"warning": IP_WARNING}),
            }
        return _connect_profile(state, profile, restart=action == "restart")


def _connect_profile(
    state: MainVPN, profile: Profile, *, restart: bool, scheduled: bool = False
) -> dict[str, Any]:
    _validate_profile(state, profile)
    connections.check_key_available(profile, main=True)
    _require_protection()
    if (
        not restart
        and state.desired_up
        and not state.guard.passthrough
        and main_guard.index(state.token) is not None
    ):
        return {"main_vpn": _verify_online(state, allow_unverified_ip=True)}

    def apply(_: str) -> dict[str, Any]:
        candidate = _close(replace(state, desired_up=True))
        if not scheduled:
            automatic.begin(profile, "main")
        try:
            _use_profile(candidate, profile)
        except (BusyError, InvalidProfileError):
            raise
        except (VpnError, OSError):
            if restart:
                raise
            candidate = _close(candidate) if candidate.kill_switch else _use_default(candidate)
            return _waiting(candidate)
        if not restart:
            observation = automatic_health(candidate)
            if observation.issue:
                return _waiting(fallback(candidate, observation.issue))
        report = _verify_online(candidate, allow_unverified_ip=not restart or scheduled)
        if not scheduled:
            automatic.record_connection(profile.name)
        return {"main_vpn": report}

    return recovery.start_network({"main_update": _snapshot(state)}, apply, confirm=False)


def scheduled_restart(state: MainVPN, profile: Profile) -> automatic.IPResult:
    """Use the same guarded restart and independent rollback as a manual Restart."""
    report = _connect_profile(state, profile, restart=True, scheduled=True)["main_vpn"]
    address = report["public_ip"]
    return address, None if address else ReconnectIssue.IP


def _waiting(state: MainVPN) -> dict[str, Any]:
    return {
        "main_vpn": _health(state, check_ip=False),
        "warning": "Connection unavailable. Automatic recovery is active.",
    }


def automatic_health(state: MainVPN) -> automatic.Observation:
    index = main_guard.index(state.token)
    if index is None:
        return automatic.Observation(ReconnectIssue.LINK)
    if not (
        main_guard.protected(state.guard, state.token, index)
        and main_guard.routes_match(state.guard)
    ):
        return automatic.Observation(ReconnectIssue.ROUTE)
    address = probes.lookup_main_probe(main_guard.DEVICE)
    return (
        automatic.Observation(address=address)
        if address
        else automatic.Observation(
            ReconnectIssue.DNS
            if automatic.recent_handshake(probes.main_last_handshake(main_guard.DEVICE))
            else ReconnectIssue.PEER
        )
    )


def verify_reconnect_ip(address: str) -> automatic.IPResult:
    public = probes.main_public_ip(main_guard.DEVICE, address)
    return public, None if public else ReconnectIssue.IP


def reconnect(state: MainVPN, profile: Profile) -> None:
    # Honor the saved policy and numeric endpoint. Never start a new activation
    # transaction or release the guard on a reconnect failure.
    _require_protection()
    _validate_profile(state, profile)
    connections.check_key_available(profile, main=True)
    allow_default = state.guard.passthrough and not state.kill_switch
    state = _close(replace(state, desired_up=True))
    try:
        _use_profile(state, profile)
    except (VpnError, OSError):
        if allow_default:
            _use_default(state)
        else:
            _close(state)
        raise


def fallback(state: MainVPN, issue: ReconnectIssue | None, *, retry: bool = False) -> MainVPN:
    if (
        not state.kill_switch
        and not state.guard.passthrough
        and (issue in (ReconnectIssue.LINK, ReconnectIssue.PEER) or (retry and issue is not None))
    ):
        return _use_default(state)
    return state


def restore(token: str) -> None:
    """Undo an uncommitted activation, restoring the original underlay and DNS."""
    state = current()
    if state is None:
        return
    if state.token != token:
        raise VpnError("Main VPN state does not match the recovery journal.")
    for name in state.guard.apps:
        exclusions.stop_app(state, name)
        state = require(token)
    if state.guard.app:
        exclusions.stop_app(state)
        state = require(token)
    direct.remove_forwarding()
    main_guard.direct_routes(state.guard, replace(state.guard, destinations=()))
    main_guard.release(state.guard, state.token)
    _path().unlink(missing_ok=True)
    config.sync_directory(_path().parent)


def release() -> dict[str, Any]:
    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    with config.change_lock(config.LOCK_FILE), recovery.main_operation():
        state = require()
        restore(state.token)
        automatic.pause(state.profile)
    return {
        "main_vpn": {"profile": state.profile, "protection": "released", "connection": "down"},
        "warning": recovery.EMERGENCY_WARNING,
    }


def boot() -> bool:
    with recovery.main_operation():
        direct.clear_stale_forwarding()
        state = current()
        if state is None:
            return False
        firewall = main_network.nftables_service_state()
        if reasons := main_preview.blockers({"firewall": firewall}):
            raise VpnError(reasons[0]["message"])
        index = main_guard.index(state.token)
        armed = automatic.main_autostart(state.profile)
        if index is not None or (state.kill_switch and (state.desired_up or armed)):
            state = _network(state, default=False)
            main_guard.arm(state.guard, state.token, index, before_network=True)
            save(state)
        else:
            _use_default(state)
        systemd.queue_main_lan()
        return True


def boot_lan() -> None:
    with recovery.main_operation():
        state = current()
        if state is not None and not state.guard.passthrough:
            main_guard.local_policy(state.guard)
