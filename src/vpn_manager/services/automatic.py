"""Per-profile boot intent and recovery, serialized with manual changes."""

import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from math import ceil
from pathlib import Path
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
from vpn_manager.linux import main_guard, namespace, probes, socks, systemd
from vpn_manager.services import connections, duplicate_ip, health, proxy, recovery, schedule
from vpn_manager.services.profiles import Profile, ProfileStore, resource_name

DELAYS = (20, 40, 80, 120, 300)
HANDSHAKE_FRESH_SECONDS = 180
IPResult = tuple[str | None, Issue | None]


@dataclass(frozen=True)
class Retry:
    mode: str
    attempts: int = 0
    due: int = 0
    reason: str | None = None
    blocked: bool = False
    connected_at: int | None = None
    scheduled_interval: int = 0
    scheduled_since: int | None = None
    scheduled_pending: bool = False
    before_ip: str | None = None
    after_ip: str | None = None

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
            or type(state.scheduled_interval) is not int
            or state.scheduled_interval < 0
            or any(
                value is not None and (type(value) is not int or value < 0)
                for value in (state.connected_at, state.scheduled_since)
            )
            or type(state.scheduled_pending) is not bool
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


def _deadline(state: Retry, seconds: int) -> int | None:
    if seconds and state.scheduled_interval == seconds and state.scheduled_since is not None:
        return state.scheduled_since + seconds
    return None


def _wall_time(deadline: int) -> str | None:
    remaining = max(0, deadline - monotonic())
    try:
        return datetime.fromtimestamp(time() + remaining, UTC).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _recovering(state: Retry) -> bool:
    return bool(state.due or state.attempts or state.blocked or state.scheduled_pending)


def schedule_status(name: str) -> dict[str, Any]:
    seconds = schedule.interval(name)
    state = _state(name)
    due = None
    if not seconds:
        status = "off"
    elif state is None or state.mode == "down":
        status = "paused"
    elif _recovering(state):
        status = "recovering"
    else:
        due = _deadline(state, seconds)
        status = "scheduled" if due is not None else "waiting"
    return {
        "profile": name,
        **_recovery_status(state),
        "scheduled_reconnect": {
            "interval_seconds": seconds,
            "status": status,
            "next_at": _wall_time(due) if due is not None else None,
            "before_ip": state.before_ip if state else None,
            "after_ip": state.after_ip if state else None,
        },
    }


def configure_schedule(name: str, setting: str) -> dict[str, Any]:
    if setting == "status":
        return schedule_status(name)
    seconds = schedule.parse(setting)
    state = _state(name)
    previous = schedule.interval(name) if seconds else 0
    if seconds and previous == seconds:
        return schedule_status(name)
    if seconds:
        # A timer reading a new interval with an old runtime record starts a fresh countdown.
        schedule.save(name, seconds)
    if state and state.mode != "down":
        since = None
        due = _deadline(state, previous)
        now = ceil(monotonic())
        if seconds and not _recovering(state):
            since = state.scheduled_since if previous else state.connected_at
            if since is None or (due is not None and due <= now) or since + seconds <= now:
                since = now
        _save(name, replace(state, scheduled_interval=seconds, scheduled_since=since))
    if not seconds:
        schedule.save(name, 0)
    report = schedule_status(name)
    return {**report, "warning": schedule.WARNING} if seconds else report


def duplicate_status(name: str) -> dict[str, Any]:
    return {
        "profile": name,
        "auto_resolve_duplicate_ip": duplicate_ip.report(name, active=connections.requested(name)),
    }


def configure_duplicate_ip(profile: Profile, enabled: bool, store: ProfileStore) -> dict[str, Any]:
    name = profile.name
    if enabled != duplicate_ip.enabled(name):
        if enabled and proxy.requested(name):
            proxy.hold(name)
        duplicate_ip.save_setting(name, enabled)
        duplicate_ip.clear(name)
    else:
        # Persist explicit settings, including an opt-out from the default.
        duplicate_ip.save_setting(name, enabled)
    if proxy.requested(name) and namespace.link_is_up(resource_name(name)):
        proxy.start(profile, store)
    check_duplicates(name, store)
    return duplicate_status(name)


def record_connection(name: str, *, independent: bool = False) -> None:
    seconds = schedule.interval(name)
    if (state := _state(name)) and state.mode != "down":
        now = ceil(monotonic())
        _save(
            name,
            replace(
                state,
                connected_at=now,
                scheduled_interval=seconds,
                scheduled_since=now if seconds else None,
            ),
        )
    if independent:
        duplicate_ip.clear(name)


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
    setting = _setting(name)
    return {
        "profile": name,
        "autostart": setting,
        "autostart_armed": bool(setting and systemd.timer_enabled(_timer(name))),
        **_recovery_status(_state(name)),
    }


def _recovery_status(state: Retry | None) -> dict[str, Any]:
    status, next_retry = "idle", None
    if state and state.mode != "down":
        if state.blocked:
            status = "blocked"
        elif state.due:
            status = "waiting"
            next_retry = _wall_time(state.due)
        else:
            status = "monitoring"
    return {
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
    duplicate_ip.clear(name)


def restore_intent(name: str, state: Retry | None) -> None:
    if state is None:
        (config.RUNTIME_DIR / (resource_name(name) + ".retry.json")).unlink(missing_ok=True)
    else:
        _save(name, state)


def recent_handshake(handshake: int | None) -> bool:
    return handshake is not None and 0 <= time() - handshake < HANDSHAKE_FRESH_SECONDS


def _proxy_health(profile: Profile, address: str) -> Observation:
    name = profile.name
    if proxy.requested(name):
        host, relay = proxy.proxy_units(name)
        if systemd.service_state(relay) != "active":
            return Observation(Issue.PROXY)
        if (not duplicate_ip.enabled(name) or proxy.permitted(name)) and (
            profile.port is None
            or systemd.service_state(host) != "active"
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
    proxy.revoke(name)
    if issue == Issue.PROXY:
        systemd.stop_for_recovery(*units)
        if proxy.requested(name):
            proxy.start(profile, ProfileStore())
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
            proxy.start(profile, ProfileStore())
        except VpnError:
            return Observation(Issue.PROXY)
    return _observe_profile(profile)


def _verify_profile_ip(profile: Profile, address: str) -> IPResult:
    tunnel = probes.public_ip(namespace=resource_name(profile.name), address=address)
    if not tunnel:
        return None, Issue.IP
    if proxy.requested(profile.name):
        through_proxy = (
            probes.public_ip(port=profile.port)
            if proxy.permitted(profile.name)
            else probes.relay_public_ip(profile.name)
        )
        if not through_proxy:
            return None, Issue.IP
        if through_proxy != tunnel:
            return None, Issue.IP_MISMATCH
    return tunnel, None


class _DiscardProbe(Exception):
    """End this tick without committing a result from an earlier connection."""


def _probe_version() -> dict[Path, tuple[int, int, int]]:
    """Track atomic replacements, including a rollback back to identical settings."""
    store = ProfileStore()
    versions = {}

    def record(path: Path) -> None:
        stat = path.stat()
        versions[path] = stat.st_dev, stat.st_ino, stat.st_ctime_ns

    # Config and keys, main role and recovery journal, intent, timers, tunnel
    # starts, proxy requests and permits all use atomic files in these directories.
    for directory in {store.directory, store.keys.directory, config.STATE_DIR, config.RUNTIME_DIR}:
        if directory.exists():
            record(directory)
            for path in directory.iterdir():
                record(path)
    for path in namespace.NETNS_DIR.glob("vpm-*"):
        record(path)
    main_link = Path("/sys/class/net") / main_guard.DEVICE
    if main_link.exists():
        record(main_link)
    return versions


class _Monitor:
    """Only timer probes may yield both locks. Manual transactions stay atomic."""

    def __init__(self, locks: ExitStack) -> None:
        self.locks = locks

    def acquire(self, *, wait_seconds: float | None = 0) -> None:
        self.locks.enter_context(config.change_lock(config.LOCK_FILE, wait_seconds=wait_seconds))
        self.locks.enter_context(recovery.main_operation())

    @contextmanager
    def probe(self, *, audit: list[dict[str, Any]] | None = None) -> Iterator[None]:
        if audit is not None and not config.audit_gate().exists():
            # Create before the snapshot so opening the gate cannot invalidate it.
            config.audit_gate().touch(mode=0o600)
        version = _probe_version()
        self.locks.close()
        try:
            yield
        finally:
            try:
                if audit and any(row.get("duplicates") for row in audit):
                    # Drain existing readers only for a detected conflict.
                    # Wait without recovery.lock, then validate before acting.
                    with config.change_lock(config.audit_gate(), wait_seconds=None):
                        self.acquire(wait_seconds=None)
                else:
                    self.acquire(wait_seconds=3)
                if _probe_version() != version:
                    raise _DiscardProbe
            except (OSError, VpnError) as error:
                # Never let a scheduled restart's error handler write without
                # both locks or restore old intent over a concurrent Disconnect.
                raise _DiscardProbe(error) from error


def _restart_profile(profile: Profile, monitor: _Monitor | None = None) -> IPResult:
    observation = _reconnect(profile, Issue.LINK, rotate_endpoint=False)
    if observation.address:
        with monitor.probe() if monitor else nullcontext():
            return _verify_profile_ip(profile, observation.address)
    return None, observation.issue or Issue.START


def _log(issue: Issue) -> None:
    print(f"Reconnect — {issue}", file=sys.stderr)


def _block(name: str, state: Retry, issue: Issue, *, detail: str | None = None) -> None:
    blocked = replace(state, due=0, reason=detail or issue, blocked=True)
    if blocked != state:
        _save(name, blocked)
        _log(issue)


def _schedule(name: str, state: Retry, attempts: int, issue: Issue, now: int) -> None:
    delay = DELAYS[min(attempts, len(DELAYS) - 1)]
    if attempts == len(DELAYS) - 1 or state.legacy_exhausted:
        # Spread the first long retry across timer ticks. Later attempts keep
        # the resulting phase and use the same 300-second minimum.
        delay += crc32(name.encode("ascii")) % 60
    _save(name, replace(state, attempts=attempts, due=now + delay, reason=issue, blocked=False))
    _log(issue)


def _finish(name: str, state: Retry, result: IPResult, seconds: int) -> None:
    address, problem = result
    now = ceil(monotonic())
    _save(
        name,
        replace(
            state,
            attempts=0,
            due=0,
            blocked=False,
            reason=problem,
            connected_at=now,
            scheduled_interval=seconds,
            scheduled_since=now if seconds else None,
            after_ip=address if state.scheduled_pending else state.after_ip,
            scheduled_pending=False,
        ),
    )
    if problem:
        _log(problem)


def _duplicate_due(name: str) -> bool:
    if not connections.requested(name) or not duplicate_ip.enabled(name):
        return False
    resolution = duplicate_ip.state(name)
    now = monotonic()
    return (
        now >= duplicate_ip.next_check()
        or resolution.status == "checking"
        or (resolution.status == "resolving" and now >= resolution.due)
    )


def _active(report: dict[str, Any]) -> bool:
    return report["tunnel_link"] == "up" or report["tunnel_unit"] in {
        "active",
        "activating",
        "reloading",
        "deactivating",
    }


def _audit_duplicates(store: ProfileStore, monitor: _Monitor | None) -> list[Profile]:
    """Take one fresh snapshot and close losing listeners before opening any."""
    from vpn_manager.services import main_vpn

    main = main_vpn.current()
    profiles = [item for item in store.list() if not main or item.name != main.profile]
    enabled = [
        profile
        for profile in profiles
        if connections.requested(profile.name) and duplicate_ip.enabled(profile.name)
    ]
    if not enabled:
        return []
    for profile in enabled:
        if proxy.requested(profile.name) and not proxy.permitted(profile.name):
            # A listener inherited from v1.3.0 has no permit. The installer leaves
            # it alone. The first monitor tick closes it before checking its IP.
            proxy.hold(profile.name)

    active: list[dict[str, Any]] = []
    with monitor.probe(audit=active) if monitor else nullcontext():
        reports = health.measure_all(profiles, probe_relay=True)
        if main:
            status = main_vpn.status()
            if status["link_up"]:
                reports.append(
                    {
                        "profile": main.profile,
                        "desired_up": True,
                        "tunnel_link": "up",
                        "tunnel_unit": None,
                        "public_ip": status["public_ip"]
                        if health.main_state(status) == "healthy"
                        else None,
                    }
                )
        # A tunnel with pending intent but no live link cannot carry a duplicate IP.
        active.extend(row for row in reports if _active(row))
        health.annotate_duplicates(active)
    uncertain = any(row["public_ip"] is None for row in active)
    by_name = {row["profile"]: row for row in active}
    managed = {profile.name for profile in enabled}
    start, retry = [], []
    for profile in enabled:
        name = profile.name
        previous = duplicate_ip.state(name)
        row = by_name.get(name, {})
        address = row.get("public_ip")
        peers = tuple(row.get("duplicates", ()))
        stay_open = (
            previous.status == "online"
            and bool(address)
            and (not uncertain or previous.address == address)
            and (not proxy.requested(name) or proxy.permitted(name))
        )
        loses = bool(peers) and (
            any(peer not in managed for peer in peers)
            or duplicate_ip.keeps_connection([name, *peers]) != name
        )
        if row.get("uniqueness") == "verified" or (stay_open and not loses):
            result = duplicate_ip.Resolution(
                attempts=previous.attempts, status="online", address=address, duplicates=peers
            )
            if proxy.requested(name) and not row["proxy_listening"]:
                if proxy.permitted(name):
                    proxy.hold(name)
                start.append((profile, result))
                continue
        else:
            if proxy.requested(name):
                proxy.hold(name)
            reason = "duplicate_ip" if peers else "unique_ip_unverified"
            if address is None and row.get("reasons"):
                reason = row["reasons"][0]
            result = duplicate_ip.Resolution(
                attempts=0 if previous.status == "online" else previous.attempts,
                status="resolving" if loses else "blocked",
                duplicates=peers,
                due=previous.due,
                reason=reason,
            )
            if loses:
                retry.append(profile)
        if result != previous:
            duplicate_ip.save(name, result)
    for profile, result in start:
        try:
            proxy.publish(profile)
        except VpnError:
            result = replace(result, status="blocked", reason="proxy_unavailable")
        duplicate_ip.save(profile.name, result)
    duplicate_ip.record_check(ceil(monotonic()))
    return retry


def check_duplicates(name: str, store: ProfileStore, monitor: _Monitor | None = None) -> None:
    """Check immediately under the caller's change lock, then recover one losing profile."""
    candidates = _audit_duplicates(store, monitor)
    now = monotonic()
    due = [
        item
        for item in candidates
        if duplicate_ip.state(item.name).due <= now
        and (state := _state(item.name))
        and state.mode == "profile"
        and not _recovering(state)
    ]
    if not due:
        return
    profile = next((item for item in due if item.name == name), due[0])
    name = profile.name
    while True:
        previous = duplicate_ip.state(name)
        retry = _state(name)
        if not retry or retry.mode != "profile" or _recovering(retry):
            return
        seconds = schedule.interval(name)
        if (deadline := _deadline(retry, seconds)) is not None and deadline <= monotonic():
            return
        attempts = previous.attempts + 1
        duplicate_ip.save(name, replace(previous, attempts=attempts))
        try:
            observation = _reconnect(profile, Issue.LINK, rotate_endpoint=False)
        except BusyError:
            duplicate_ip.save(name, previous)
            raise
        except KeyConflictError as error:
            _block(name, retry, Issue.KEY, detail=str(error))
        except InvalidProfileError:
            _block(name, retry, Issue.CONFIG)
        except ServiceStopError:
            _schedule(name, retry, 0, Issue.STOP, ceil(monotonic()))
        except (OSError, VpnError):
            _schedule(name, retry, 0, Issue.START, ceil(monotonic()))
        else:
            if observation.address:
                _finish(name, retry, (None, None), seconds)
            else:
                _schedule(name, retry, 0, observation.issue or Issue.START, ceil(monotonic()))

        # Preserve backoff even if a concurrent writer invalidates the audit.
        delay = duplicate_ip.retry_delay(attempts)
        if monitor and delay:
            duplicate_ip.save(
                name, replace(previous, attempts=attempts, due=ceil(monotonic()) + delay)
            )
        candidates = _audit_duplicates(store, monitor)
        result = duplicate_ip.state(name)
        if result.status == "online":
            return
        if delay:
            deadline = ceil(monotonic()) + delay
            if result.due != deadline:
                duplicate_ip.save(name, replace(result, due=deadline))
            return
        if profile not in candidates:
            return


def _run_scheduled(
    name: str,
    state: Retry,
    before: str | None,
    restart: Callable[[], IPResult],
    seconds: int,
) -> None:
    pending = replace(state, scheduled_pending=True, before_ip=before, after_ip=None)
    _save(name, pending)
    try:
        after, issue = restart()
    except KeyConflictError as error:
        _block(name, pending, Issue.KEY, detail=str(error))
        return
    except InvalidProfileError:
        _block(name, pending, Issue.CONFIG)
        return
    except BusyError:
        _save(name, state)
        raise
    except ServiceStopError:
        after, issue = None, Issue.STOP
    except (OSError, VpnError):
        after, issue = None, Issue.START
    if issue in (None, Issue.IP, Issue.IP_MISMATCH):
        _finish(name, pending, (after, issue), seconds)
    else:
        _schedule(name, pending, 0, issue, ceil(monotonic()))


def _check(
    name: str,
    state: Retry,
    observation: Observation,
    reconnect: Callable[[Issue], Observation],
    verify_ip: Callable[[str], IPResult],
    *,
    immediate: bool = False,
    restart: Callable[[], IPResult] | None = None,
) -> bool:
    """Run recovery or a due schedule. Return whether the connection was idle."""
    seconds = schedule.interval(name)
    if observation.address:
        if _recovering(state) or immediate:
            result = (
                verify_ip(observation.address)
                if state.attempts or state.scheduled_pending
                else (None, None)
            )
            _finish(name, state, result, seconds)
            return False
        elif seconds and restart is not None:
            due = _deadline(state, seconds)
            if due is None:
                now = ceil(monotonic())
                _save(
                    name,
                    replace(
                        state, scheduled_interval=seconds, scheduled_since=now, connected_at=now
                    ),
                )
            elif due <= monotonic():
                before, _ = verify_ip(observation.address)
                _run_scheduled(name, state, before, restart, seconds)
                return False
        return True
    issue = observation.issue or Issue.TUNNEL
    now = int(monotonic())
    if state.legacy_exhausted or (not state.due and not immediate and not state.blocked):
        _schedule(name, state, state.attempts, issue, ceil(monotonic()))
        return False
    if state.due > now:
        return False
    try:
        result = reconnect(issue)
    except KeyConflictError as error:
        _block(name, state, Issue.KEY, detail=str(error))
        return False
    except InvalidProfileError:
        _block(name, state, Issue.CONFIG)
        return False
    except BusyError:
        raise
    except ServiceStopError:
        result = Observation(Issue.STOP)
    except (OSError, VpnError):
        result = Observation(Issue.PROXY if issue == Issue.PROXY else Issue.START)
    if result.address:
        _finish(name, state, verify_ip(result.address), seconds)
    else:
        _schedule(name, state, state.attempts + 1, result.issue or issue, ceil(monotonic()))
    return False


def _needs_update(name: str) -> bool:
    """Observe under a shared lock, acquiring the write lock only for an update."""
    from vpn_manager.services import main_vpn

    state = _state(name)
    if state is None:
        return _setting(name) is not None or _duplicate_due(name)
    if state.mode == "down":
        return False
    main = main_vpn.current()
    if (state.mode == "main") != bool(main and main.profile == name):
        return False
    if main and state.mode == "main" and not main.desired_up:
        return False
    if (
        _duplicate_due(name)
        or state.legacy_exhausted
        or state.blocked
        or 0 < state.due <= int(monotonic())
    ):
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
    if observation.address:
        seconds = schedule.interval(name)
        due = _deadline(state, seconds)
        return _recovering(state) or bool(seconds and (due is None or due <= monotonic()))
    return not state.due


def tick(name: str) -> None:
    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    with config.change_lock(config.LOCK_FILE, shared=True):
        if not _needs_update(name):
            return

    # Other timers may still read health but cannot run a second retry loop.
    with config.change_lock(config.RUNTIME_DIR / "monitor.lock"), ExitStack() as locks:
        monitor = _Monitor(locks)
        monitor.acquire()
        try:
            _update(name, monitor)
        except _DiscardProbe as discarded:
            if discarded.__cause__ is not None:
                raise discarded.__cause__ from None
            # A newer transaction owns the decision. Re-evaluate on the next tick.


def _update(name: str, monitor: _Monitor) -> None:
    """Re-read intent, role, profile and health after the gap between locks."""
    from vpn_manager.services import main_vpn

    state = _state(name)
    boot = state is None
    mode = _setting(name) if boot else state.mode
    if boot and connections.requested(name):
        mode, boot = "profile", False
    if mode not in ("main", "profile"):
        return
    main = main_vpn.current()
    if (mode == "main") != bool(main and main.profile == name):
        return
    if state is None:
        state = Retry(mode)
        if not boot:
            _save(name, state)
    try:
        profile = ProfileStore().get(name)
    except VpnError:
        _block(name, state, Issue.CONFIG)
        return
    if profile.replacement_pending:
        _block(name, state, Issue.RECOVERY)
        return

    def verify(address: str) -> IPResult:
        with monitor.probe():
            if mode == "main":
                return main_vpn.verify_reconnect_ip(address)
            return _verify_profile_ip(profile, address)

    if mode == "main":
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
        idle = _check(
            name,
            state,
            observation,
            reconnect_main,
            verify,
            immediate=boot or observation.issue == Issue.LINK,
            restart=lambda: main_vpn.scheduled_restart(main, profile),
        )
        if not idle:
            check_duplicates(name, ProfileStore(), monitor)
    else:
        if boot and profile.port is not None:
            proxy.record_request(profile)
        if duplicate_ip.enabled(name) and proxy.requested(name) and not proxy.permitted(name):
            proxy.hold(name)
        restart = (
            (lambda: _restart_profile(profile, monitor)) if connections.requested(name) else None
        )
        observation = Observation(Issue.TUNNEL)
        if not boot:
            with monitor.probe():
                observation = _observe_profile(profile)
        idle = _check(
            name,
            state,
            observation,
            lambda issue: _reconnect(profile, issue, rotate_endpoint=not boot),
            verify,
            immediate=boot,
            restart=restart,
        )
        if not idle or _duplicate_due(name):
            check_duplicates(name, ProfileStore(), monitor)
