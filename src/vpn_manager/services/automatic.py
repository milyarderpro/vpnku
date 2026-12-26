"""Per-profile boot intent and recovery, serialized with manual changes."""

import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from math import ceil
from time import monotonic, time
from typing import Any
from zlib import crc32

from vpn_manager import config
from vpn_manager.errors import (
    BusyError,
    InvalidProfileError,
    KeyConflictError,
    ServiceStopError,
    VpnError,
)
from vpn_manager.errors import ReconnectIssue as Issue
from vpn_manager.linux import namespace, probes, socks, systemd
from vpn_manager.services import connections, proxy, recovery
from vpn_manager.services.profiles import Profile, ProfileStore, resource_name

DELAYS = (20, 40, 80, 120, 300)
HANDSHAKE_FRESH_SECONDS = 180


@dataclass(frozen=True)
class Retry:
    mode: str
    attempts: int = 0
    due: int = 0
    reason: str | None = None
    blocked: bool = False

    @property
    def legacy_exhausted(self) -> bool:
        return self.attempts >= 4 and self.reason is None


@dataclass(frozen=True)
class Observation:
    issue: Issue | None = None
    address: str | None = None


def _timer(name: str) -> str:
    resource_name(name)
    return f"vpn-manager-auto@{name}.timer"


def _state(name: str) -> Retry | None:
    path = config.RUNTIME_DIR / (resource_name(name) + ".retry.json")
    if not path.exists():
        return None
    try:
        state = Retry(**config.read_json(path))
        if (
            state.mode not in ("profile", "main", "down")
            or any(type(value) is not int or value < 0 for value in (state.attempts, state.due))
            or (state.reason is not None and not isinstance(state.reason, str))
            or type(state.blocked) is not bool
        ):
            raise ValueError
    except (TypeError, ValueError):
        raise VpnError("Invalid reconnect state.") from None
    return state


def _save(name: str, state: Retry) -> None:
    config.write_json(config.RUNTIME_DIR / (resource_name(name) + ".retry.json"), asdict(state))


def _setting(name: str) -> str | None:
    path = config.STATE_DIR / (resource_name(name) + ".autostart")
    if not path.exists():
        return None
    mode = config.read_json(path)
    if mode not in ("profile", "main"):
        raise VpnError("Invalid autostart setting.")
    return mode


def main_autostart(name: str) -> bool:
    return _setting(name) == "main" and systemd.timer_enabled(_timer(name))


def configure(profile: Profile, action: str, mode: str) -> dict[str, Any]:
    name = profile.name
    path = config.STATE_DIR / (resource_name(name) + ".autostart")
    if action == "off":
        path.unlink(missing_ok=True)
        config.sync_directory(path.parent)
        systemd.configure_timer("disable", _timer(name))
    elif action == "on":
        systemd.configure_timer("enable", _timer(name))
        config.write_json(path, mode)
    state = _state(name)
    setting = _setting(name)
    status, next_retry = "idle", None
    if state and state.mode != "down":
        if state.blocked:
            status = "blocked"
        elif state.due:
            status = "waiting"
            remaining = max(0, state.due - int(monotonic()))
            next_retry = datetime.fromtimestamp(time() + remaining, UTC).isoformat()
        else:
            status = "monitoring"
    return {
        "profile": name,
        "autostart": setting,
        "autostart_armed": bool(setting and systemd.timer_enabled(_timer(name))),
        "reconnect": status,
        "reconnect_attempts": state.attempts if state else 0,
        "reconnect_next_retry": next_retry,
        "reconnect_reason": state.reason if state else None,
    }


def begin(profile: Profile, mode: str) -> None:
    systemd.change_services("start", _timer(profile.name))
    _save(profile.name, Retry(mode))


def pause(name: str) -> None:
    _save(name, Retry("down"))


def restore_intent(name: str, state: Retry | None) -> None:
    if state is None:
        (config.RUNTIME_DIR / (resource_name(name) + ".retry.json")).unlink(missing_ok=True)
    else:
        _save(name, state)


def recent_handshake(handshake: int | None) -> bool:
    return handshake is not None and 0 <= time() - handshake < HANDSHAKE_FRESH_SECONDS


def _proxy_health(profile: Profile, address: str) -> Observation:
    if proxy.requested(profile.name) and (
        profile.port is None
        or any(systemd.service_state(unit) != "active" for unit in proxy.proxy_units(profile.name))
        or not socks.socks_responds(profile.port)
    ):
        return Observation(Issue.PROXY)
    return Observation(address=address)


def _observe_profile(profile: Profile) -> Observation:
    name = resource_name(profile.name)
    if systemd.service_state(connections.network_unit(profile.name)) != "active":
        return Observation(Issue.TUNNEL)
    if not namespace.link_is_up(name):
        return Observation(Issue.LINK)
    if not probes.route_guard_present(name):
        return Observation(Issue.ROUTE)
    address = probes.lookup_probe_host(name)
    if not address:
        handshake = probes.last_handshake(name)
        # A recent WireGuard handshake distinguishes DNS trouble from a dead peer
        # even while the interface is administratively up.
        return Observation(Issue.DNS if recent_handshake(handshake) else Issue.PEER)
    return _proxy_health(profile, address)


def _reconnect(profile: Profile, issue: Issue, *, rotate_endpoint: bool) -> Observation:
    if issue == Issue.DNS:
        return Observation(issue)
    name = profile.name
    connections.check_key_available(profile)
    units = proxy.proxy_units(name)
    if issue == Issue.PROXY:
        systemd.stop_for_recovery(*units)
        if proxy.requested(name):
            proxy.start(profile)
        return _observe_profile(profile)

    systemd.stop_for_recovery(*units, connections.network_unit(name))
    resource = resource_name(name)
    if namespace.resources_present(resource):
        namespace.remove_namespace(resource)
        if namespace.namespace_exists(resource):
            raise ServiceStopError(Issue.STOP)
    connections.start(profile, start_proxy=False, rotate_endpoint=rotate_endpoint)
    if proxy.requested(name):
        try:
            # Proxy startup checks the link and route guard independently of DNS.
            proxy.start(profile)
        except VpnError:
            return Observation(Issue.PROXY)
    return _observe_profile(profile)


def _verify_profile_ip(profile: Profile, address: str) -> Issue | None:
    tunnel = probes.public_ip(namespace=resource_name(profile.name), address=address)
    if not tunnel:
        return Issue.IP
    if proxy.requested(profile.name):
        through_proxy = probes.public_ip(port=profile.port)
        if not through_proxy:
            return Issue.IP
        if through_proxy != tunnel:
            return Issue.IP_MISMATCH
    return None


def _log(issue: Issue) -> None:
    print(f"Reconnect — {issue}", file=sys.stderr)


def _block(name: str, state: Retry, issue: Issue, *, detail: str | None = None) -> None:
    blocked = Retry(state.mode, state.attempts, reason=detail or issue, blocked=True)
    if blocked != state:
        _save(name, blocked)
        _log(issue)


def _schedule(name: str, state: Retry, attempts: int, issue: Issue, now: int) -> None:
    delay = DELAYS[min(attempts, len(DELAYS) - 1)]
    if attempts == len(DELAYS) - 1 or state.legacy_exhausted:
        # Spread the first long retry across timer ticks. Later attempts keep
        # the resulting phase and use the same 300-second minimum.
        delay += crc32(name.encode("ascii")) % 60
    _save(name, Retry(state.mode, attempts, now + delay, issue))
    _log(issue)


def _finish(name: str, state: Retry, problem: Issue | None) -> None:
    _save(name, Retry(state.mode, reason=problem))
    if problem:
        _log(problem)


def _check(
    name: str,
    state: Retry,
    observation: Observation,
    reconnect: Callable[[Issue], Observation],
    verify_ip: Callable[[str], Issue | None],
    *,
    immediate: bool = False,
) -> None:
    if observation.address:
        if state.attempts or state.due or state.blocked or immediate:
            problem = verify_ip(observation.address) if state.attempts else None
            _finish(name, state, problem)
        return
    issue = observation.issue or Issue.TUNNEL
    now = int(monotonic())
    if state.legacy_exhausted or (not state.due and not immediate and not state.blocked):
        _schedule(name, state, state.attempts, issue, ceil(monotonic()))
        return
    if state.due > now:
        return
    try:
        result = reconnect(issue)
    except KeyConflictError as error:
        _block(name, state, Issue.KEY, detail=str(error))
        return
    except InvalidProfileError:
        _block(name, state, Issue.CONFIG)
        return
    except BusyError:
        raise
    except ServiceStopError:
        result = Observation(Issue.STOP)
    except (OSError, VpnError):
        result = Observation(Issue.PROXY if issue == Issue.PROXY else Issue.START)
    if result.address:
        _finish(name, state, verify_ip(result.address))
    else:
        _schedule(name, state, state.attempts + 1, result.issue or issue, ceil(monotonic()))


def _needs_update(name: str) -> bool:
    """Observe under a shared lock, acquiring the write lock only for an update."""
    from vpn_manager.services import main_vpn

    state = _state(name)
    if state is None:
        return _setting(name) is not None
    if state.mode == "down":
        return False
    main = main_vpn.current()
    if (state.mode == "main") != bool(main and main.profile == name):
        return False
    if main and state.mode == "main" and not main.desired_up:
        return False
    if state.legacy_exhausted or state.blocked or 0 < state.due <= int(monotonic()):
        return True
    try:
        profile = ProfileStore().get(name)
    except VpnError:
        return True
    if profile.replacement_pending:
        return True
    if state.mode == "profile":
        observation = _observe_profile(profile)
    else:
        with recovery.preview_guard() as pending:
            if pending:
                raise BusyError("Recovery pending. Retry the health check later.")
            current = main_vpn.current()
            if current is None or current.profile != name:
                return False
            observation = main_vpn.automatic_health(current)
            if (
                not current.kill_switch
                and not current.guard.passthrough
                and observation.issue in (Issue.LINK, Issue.PEER)
            ):
                # The retry deadline delays connects, not restoration of the requested underlay.
                return True
    return bool(state.due) == bool(observation.address)


def tick(name: str) -> None:
    from vpn_manager.services import main_vpn

    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    with config.change_lock(config.LOCK_FILE, shared=True):
        if not _needs_update(name):
            return

    # Re-read intent, role, profile and health after the gap between locks.
    with config.change_lock(config.LOCK_FILE):
        state = _state(name)
        boot = state is None
        mode = _setting(name) if boot else state.mode
        if mode not in ("main", "profile"):
            return
        main = main_vpn.current()
        if (mode == "main") != bool(main and main.profile == name):
            return
        state = state or Retry(mode)
        try:
            profile = ProfileStore().get(name)
        except VpnError:
            _block(name, state, Issue.CONFIG)
            return
        if profile.replacement_pending:
            _block(name, state, Issue.RECOVERY)
            return
        if mode == "main":
            with recovery.main_operation():
                main = main_vpn.require()
                if main.profile != name or (not boot and not main.desired_up):
                    return
                if not main.desired_up:
                    # Keep this boot's request even if a key conflict prevents reconnect.
                    main = replace(main, desired_up=True)
                    main_vpn.save(main)

                def reconnect_main(issue: Issue) -> Observation:
                    if issue == Issue.DNS:
                        return Observation(issue)
                    main_vpn.reconnect(main, profile)
                    updated = main_vpn.require()
                    result = main_vpn.automatic_health(updated)
                    if main.guard.passthrough:
                        main_vpn.fallback(updated, result.issue, retry=True)
                    return result

                observation = main_vpn.automatic_health(main)
                main = main_vpn.fallback(main, observation.issue)
                _check(
                    name,
                    state,
                    observation,
                    reconnect_main,
                    main_vpn.verify_reconnect_ip,
                    immediate=boot or observation.issue == Issue.LINK,
                )
        else:
            if boot and profile.port is not None:
                proxy.record_request(profile)
            _check(
                name,
                state,
                Observation(Issue.TUNNEL) if boot else _observe_profile(profile),
                lambda issue: _reconnect_isolated(profile, issue, rotate_endpoint=not boot),
                lambda address: _verify_profile_ip(profile, address),
                immediate=boot,
            )


def _reconnect_isolated(profile: Profile, issue: Issue, *, rotate_endpoint: bool) -> Observation:
    with recovery.main_operation():
        return _reconnect(profile, issue, rotate_endpoint=rotate_endpoint)
