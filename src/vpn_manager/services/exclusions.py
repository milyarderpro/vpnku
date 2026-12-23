"""Owner-managed Direct permissions. Only the host has destination exceptions."""

from argparse import Namespace
from dataclasses import asdict, dataclass, replace
from ipaddress import IPv4Network, ip_interface
from typing import TYPE_CHECKING, Any

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.linux import direct, main_guard, main_network
from vpn_manager.services import recovery
from vpn_manager.services.profiles import Profile, ProfileStore

if TYPE_CHECKING:
    from vpn_manager.services.main_vpn import MainVPN

WARNING = "Direct uses your real public IP."
RESERVED = tuple(
    map(
        IPv4Network,
        (
            "0.0.0.0/8",
            "127.0.0.0/8",
            "169.254.0.0/16",
            "100.64.0.0/10",
            "224.0.0.0/4",
            "240.0.0.0/4",
            direct.LINK,
        ),
    )
)


@dataclass(frozen=True)
class Rule:
    id: int
    type: str
    target: str
    enabled: bool = True

    def network(self) -> IPv4Network | None:
        if self.type == "app":
            direct.application(self.target)
            return None
        try:
            network = IPv4Network(self.target)
        except ValueError:
            raise InputError(
                "Use a canonical IPv4 address or subnet. IPv6 Direct is blocked."
            ) from None
        canonical = str(network.network_address) if self.type == "ip" else str(network)
        if (
            self.type not in {"ip", "subnet"}
            or canonical != self.target
            or network.prefixlen < 8
            or any(network.overlaps(net) for net in RESERVED)
        ):
            raise InputError("Invalid, protected or overly broad Direct target.")
        return network


@dataclass(frozen=True)
class Rules:
    next_id: int = 1
    rules: tuple[Rule, ...] = ()

    def validate(self) -> None:
        if type(self.next_id) is not int or self.next_id < 1:
            raise InputError("Invalid Direct sequence.")
        networks = []
        seen = set()
        last = 0
        for rule in self.rules:
            if (
                type(rule.id) is not int
                or not last < rule.id < self.next_id
                or type(rule.enabled) is not bool
                or not isinstance(rule.target, str)
                or rule.target in seen
            ):
                raise InputError("Invalid or duplicate Direct rule.")
            last = rule.id
            seen.add(rule.target)
            network = rule.network()
            if network:
                if any(network.overlaps(other) for other in networks):
                    raise InputError("Direct targets overlap.")
                networks.append(network)
        # Count disabled rules too so a series of enables cannot bypass the limit.
        if len(networks) > 64 or sum(n.num_addresses for n in networks) > 2**24:
            raise InputError("Direct allows up to 64 networks covering at most one /8.")

    def get(self, identifier: str) -> Rule:
        if identifier.isascii() and identifier.isdigit() and len(identifier) <= 18:
            for rule in self.rules:
                if rule.id == int(identifier):
                    return rule
        raise InputError("Unknown Direct ID. Run vpn exclude list.")

    def destinations(self) -> tuple[str, ...]:
        return tuple(str(r.network()) for r in self.rules if r.enabled and r.type != "app")

    def change(
        self, action: str, identifier: str = "", kind: str = "", target: str = ""
    ) -> "Rules":
        if action == "add":
            result = Rules(self.next_id + 1, (*self.rules, Rule(self.next_id, kind, target)))
        else:
            old = self.get(identifier)
            if action not in {"enable", "disable", "remove"}:
                raise InputError("Unknown Direct action.")
            result = Rules(
                self.next_id,
                tuple(
                    replace(r, enabled=action == "enable") if r == old else r
                    for r in self.rules
                    if r != old or action != "remove"
                ),
            )
        result.validate()
        return result


def decode(data: dict[str, Any]) -> Rules:
    try:
        result = Rules(data["next_id"], tuple(Rule(**item) for item in data["rules"]))
        result.validate()
        return result
    except (TypeError, KeyError, ValueError, InputError):
        raise VpnError("Invalid Direct configuration. Check local recovery.") from None


def load() -> Rules:
    path = config.STATE_DIR / "exclusions.json"
    return decode(config.read_json(path)) if path.exists() else Rules()


def check_profile(
    rules: Rules, profile: Profile, endpoint: str | None,
    local: tuple[tuple[str, str], ...], uplinks: tuple[str, ...],
) -> None:
    settings = profile.wireguard
    protected = [
        ip_interface(value).network
        for value in (*settings.addresses, *settings.nameservers, endpoint) if value
    ]
    protected.extend(
        IPv4Network(net) for dev, net in local if dev not in uplinks and ":" not in net
    )
    for target in rules.destinations():
        if any(IPv4Network(target).overlaps(net) for net in protected if net.version == 4):
            raise InputError(
                "Direct target overlaps a protected network, VPN address, DNS or endpoint."
            )


def policy(guard: main_guard.Guard, rules: Rules) -> main_guard.Guard:
    return replace(
        guard,
        destinations=rules.destinations(),
        app=direct.interface(),
        track_direct=rules.next_id > 1,
    )


def validate_snapshot(snapshot: dict[str, Any]) -> None:
    if not main_guard.TOKEN.fullmatch(snapshot["token"]):
        raise ValueError
    for key in ("before", "after"):
        decode(snapshot[key])
    if snapshot["launch"] is not None and not direct.NAME.fullmatch(snapshot["launch"]):
        raise ValueError


def _verified(state: "MainVPN") -> int | None:
    index = main_guard.index(state.token, up_only=False)
    if not (
        main_guard.protected(state.guard, state.token, index)
        and main_guard.routes_match(replace(state.guard, track_direct=True))
    ):
        raise VpnError("Main protection is unverified. Check local recovery.")
    return index


def _save(rules: Rules) -> None:
    config.write_json(config.STATE_DIR / "exclusions.json", asdict(rules))


def _install(state: "MainVPN", guard: main_guard.Guard, index: int | None) -> None:
    main_guard.firewall(guard, state.token, index)
    main_guard.direct_routes(state.guard, guard)


def stop_app(state: "MainVPN") -> None:
    name = state.guard.app
    if name:
        _install(
            state, replace(state.guard, app=None), main_guard.index(state.token, up_only=False)
        )
        direct.stop(name)


def restore(snapshot: dict[str, Any]) -> None:
    from vpn_manager.services import main_vpn

    state = main_vpn.require(snapshot["token"])
    before, after = decode(snapshot["before"]), decode(snapshot["after"])
    # Never recycle an ID that may already have been shown to the owner.
    before = replace(before, next_id=max(before.next_id, after.next_id))
    launch = snapshot["launch"]
    if launch and state.guard.app not in {None, launch}:
        raise VpnError("Unexpected Direct session during recovery.")
    guard = policy(state.guard, before)
    if launch:
        guard = replace(guard, app=None)
    # A crash may have happened before publication of the new configuration.
    possible = replace(
        state.guard, destinations=after.destinations(), app=launch or state.guard.app
    )
    index = main_guard.index(state.token, up_only=False)
    _install(replace(state, guard=possible), guard, index)
    if launch:
        if state.guard.app:
            direct.stop(launch)
        else:
            direct.remove_forwarding(launch)
    _save(before)


def verify(snapshot: dict[str, Any]) -> None:
    from vpn_manager.services import main_vpn

    if load() != decode(snapshot["after"]):
        raise VpnError("Direct configuration changed. Roll back.")
    _verified(main_vpn.require(snapshot["token"]))


def cleanup(name: str) -> None:
    from vpn_manager.services import main_vpn

    with config.change_lock(config.LOCK_FILE), recovery.main_operation():
        state = main_vpn.current()
        if state and state.guard.app == name:
            if direct.running(name):
                raise BusyError("Direct application is still stopping.")
            stop_app(state)


def _launch(
    state: "MainVPN", rules: Rules, target: str, environment: dict[str, str],
) -> dict[str, Any]:
    direct.application(target)
    if state.guard.app:
        if direct.running(state.guard.app):
            raise BusyError("A Direct session is already running.")
        stop_app(state)
        state = replace(state, guard=replace(state.guard, app=None))
    index = _verified(state)
    direct.remove_forwarding()
    if target == "chrome" and not main_network.upgrade_gateways_supported(
        state.guard.uplinks, state.guard.local,
    ):
        raise VpnError("Direct needs a verified IPv4 uplink.")
    name, uid, dns, uplink, session = direct.prepare(target, state.guard.uplinks, environment)
    snapshot = {
        "token": state.token,
        "before": asdict(rules),
        "after": asdict(rules),
        "launch": name,
    }

    def start(_: str) -> dict[str, Any]:
        direct.create(name, dns, target)
        guard = replace(state.guard, app=name)
        _install(state, guard, index)
        _verified(replace(state, guard=guard))
        if target == "chrome":
            direct.allow_forwarding(name, uplink)
        direct.launch(name, uid, target, session)
        return {"application": target, "warning": WARNING}

    return recovery.start_network({"direct": snapshot}, start, confirm=False)


def execute(
    options: Namespace, store: ProfileStore, environment: dict[str, str] | None = None,
) -> dict[str, Any]:
    from vpn_manager.services import main_vpn

    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    action = "run" if options.command == "run" else options.exclude_action
    with config.change_lock(config.LOCK_FILE, shared=action == "list"):
        if action == "list":
            with recovery.preview_guard():
                return {"exclusions": asdict(load())["rules"], "warning": WARNING}
        with recovery.main_operation():
            # The timer can restore the previous rules while only changes.lock is held.
            current = load()
            state = main_vpn.current()
            if action in {"run", "launch"}:
                if action == "launch":
                    rule = current.get(options.id)
                    if rule.type != "app" or not rule.enabled:
                        raise InputError("An enabled app rule is required.")
                    target = rule.target
                else:
                    target = options.target
                if not state:
                    raise InputError("Configure main protection before launching Direct.")
                return _launch(state, current, target, environment or {})
            return _change(options, store, current, state)


def _change(
    options: Namespace, store: ProfileStore, current: Rules, state: "MainVPN | None"
) -> dict[str, Any]:
    from vpn_manager.services import main_vpn

    action = options.exclude_action
    updated = current.change(
        action,
        getattr(options, "id", ""),
        getattr(options, "kind", ""),
        getattr(options, "target", ""),
    )
    report = {"exclusions": asdict(updated)["rules"], "warning": WARNING}
    if current == updated:
        return report
    if not state:
        _save(updated)
        return report
    if action in {"disable", "remove"} and state.guard.app:
        old = current.get(options.id)
        if old.type == "app" and direct.matches(old.target):
            stop_app(state)
            state = main_vpn.require(state.token)
    guard = policy(state.guard, updated)
    if guard == state.guard:
        _save(updated)
        return report
    expanding = action in {"add", "enable"} and guard.destinations != state.guard.destinations
    if expanding:
        check_profile(updated, store.get(state.profile), state.endpoint,
                      state.guard.local, state.guard.uplinks)
    index = _verified(state)
    snapshot = {
        "token": state.token,
        "before": asdict(current),
        "after": asdict(updated),
        "launch": None,
    }

    def apply(_: str) -> dict[str, Any]:
        _install(state, guard, index)
        _save(updated)
        verify(snapshot)
        return report

    return recovery.start_network({"direct": snapshot}, apply, confirm=expanding)
