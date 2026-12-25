"""Per-profile boot intent and bounded recovery, serialized with manual changes."""

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from vpn_manager import config
from vpn_manager.errors import BusyError, VpnError
from vpn_manager.linux import namespace, probes, socks, systemd
from vpn_manager.services import connections, proxy, recovery
from vpn_manager.services.profiles import Profile, ProfileStore, resource_name

DELAYS = (20, 40, 80, 120)


@dataclass(frozen=True)
class Retry:
    mode: str
    attempts: int = 0
    due: int = 0


def _timer(name: str) -> str:
    resource_name(name)
    return f"vpn-manager-auto@{name}.timer"


def _state(name: str) -> Retry | None:
    path = config.RUNTIME_DIR / (resource_name(name) + ".retry.json")
    if not path.exists():
        return None
    try:
        state = Retry(**config.read_json(path))
        if state.mode not in ("profile", "main", "down") or any(
            type(value) is not int or value < 0 for value in (state.attempts, state.due)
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
    return {
        "profile": name,
        "autostart": setting,
        "autostart_armed": bool(setting and systemd.timer_enabled(_timer(name))),
        "reconnect": (
            "idle"
            if state is None or state.mode == "down"
            else "exhausted"
            if state.attempts >= len(DELAYS)
            else "waiting"
            if state.due
            else "monitoring"
        ),
        "reconnect_attempts": state.attempts if state else 0,
    }


def begin(profile: Profile, mode: str) -> None:
    systemd.change_services("start", _timer(profile.name))
    _save(profile.name, Retry(mode))


def pause(name: str) -> None:
    _save(name, Retry("down"))


def _healthy(profile: Profile) -> bool:
    name = resource_name(profile.name)
    if not (
        systemd.service_state(connections.network_unit(profile.name)) == "active"
        and namespace.link_is_up(name)
        and probes.route_guard_present(name)
    ):
        return False
    if proxy.requested(profile.name):
        port = profile.port
        if port is None or not socks.socks_responds(port):
            return False
    return probes.lookup_probe_host(name) is not None


def _reconnect(profile: Profile) -> None:
    name = profile.name
    connections.check_key_available(profile)
    # Stop both service layers while keeping the proxy request, including if startup fails.
    systemd.change_services("stop", *proxy.proxy_units(name), connections.network_unit(name))
    connections.start(profile, start_proxy=proxy.requested(name))


def _check(
    name: str,
    state: Retry,
    healthy: bool,
    reconnect: Callable[[], None],
    *,
    immediate: bool = False,
) -> None:
    if healthy:
        if state.attempts or state.due:
            _save(name, Retry(state.mode))
        return
    if state.attempts >= len(DELAYS):
        return
    now = int(time.monotonic())
    if not state.due and not immediate:
        _save(name, Retry(state.mode, due=now + DELAYS[0]))
    elif state.due <= now:
        attempts = state.attempts + 1
        delay = DELAYS[min(attempts, len(DELAYS) - 1)]
        _save(name, Retry(state.mode, attempts, now + delay))
        reconnect()


def _needs_update(name: str) -> bool:
    """Check steady-state health without excluding other readers."""
    from vpn_manager.services import main_vpn

    state = _state(name)
    if state is None:
        return _setting(name) is not None
    if state.mode == "down":
        return False
    if state.due or state.attempts:
        return True
    main = main_vpn.current()
    if (state.mode == "main") != bool(main and main.profile == name):
        return False
    profile = ProfileStore().get(name)
    if profile.replacement_pending:
        return False
    if state.mode == "profile":
        return not _healthy(profile)
    with recovery.preview_guard() as pending:
        if pending:
            raise BusyError("Recovery pending. Retry the health check later.")
        current = main_vpn.current()
        if current is None or current.profile != name:
            return False
        return not main_vpn.automatic_health(current)[1]


def tick(name: str) -> None:
    from vpn_manager.services import main_vpn

    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    with config.change_lock(config.LOCK_FILE, shared=True):
        if not _needs_update(name):
            return

    # A manual action may have won the gap. Re-read intent, role, profile and
    # health under the exclusive lock before writing retry state or reconnecting.
    with config.change_lock(config.LOCK_FILE):
        state = _state(name)
        boot = state is None
        mode = _setting(name) if boot else state.mode
        if mode not in ("main", "profile"):
            return
        main = main_vpn.current()
        if (mode == "main") != bool(main and main.profile == name):
            return
        profile = ProfileStore().get(name)
        if profile.replacement_pending:
            return
        state = state or Retry(mode)
        if mode == "main":
            with recovery.main_operation():
                main = main_vpn.require()
                if main.profile != name:
                    return
                link, healthy = main_vpn.automatic_health(main)
                _check(
                    name,
                    state,
                    healthy,
                    lambda: main_vpn.reconnect(main, profile),
                    immediate=boot or not link,
                )
        else:
            if boot and profile.port is not None:
                proxy.record_request(profile)
            _check(
                name,
                state,
                not boot and _healthy(profile),
                lambda: _reconnect(profile),
                immediate=boot,
            )
