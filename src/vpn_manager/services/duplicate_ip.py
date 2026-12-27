"""Settings, connection order and retry state for duplicate IP resolution."""

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from re import search
from time import monotonic, monotonic_ns, time
from typing import Any

from vpn_manager import config
from vpn_manager.errors import VpnError
from vpn_manager.services.profiles import resource_name

DELAYS = (0, 0, 30, 60, 120, 180, 300)
MONITOR_SECONDS = 20
WARNING = (
    "Active sessions on this profile may be interrupted. A different public IP is not guaranteed."
)


@dataclass(frozen=True)
class Resolution:
    attempts: int = 0
    status: str = "checking"
    duplicates: tuple[str, ...] = ()
    due: int = 0
    reason: str | None = None
    address: str | None = None


def _setting(name: str) -> Path:
    return config.STATE_DIR / (resource_name(name) + ".duplicate-ip.json")


def _runtime(name: str, suffix: str) -> Path:
    return config.RUNTIME_DIR / (resource_name(name) + suffix)


def enabled(name: str) -> bool:
    path = _setting(name)
    value = config.read_json(path) if path.exists() else True
    if type(value) is not bool:
        raise VpnError("Invalid Auto Resolve Duplicate IP setting.")
    return value


def save_setting(name: str, value: bool) -> None:
    config.write_json(_setting(name), value)


def remove_setting(name: str) -> None:
    _setting(name).unlink(missing_ok=True)


def record_start(name: str) -> None:
    """Record when the tunnel came up, independent of proxy startup or repair."""
    config.write_json(_runtime(name, ".tunnel-start.json"), monotonic_ns())


def started_at(name: str) -> int | None:
    path = _runtime(name, ".tunnel-start.json")
    if not path.exists():
        return None
    value = config.read_json(path)
    return value if type(value) is int and value >= 0 else None


def state(name: str) -> Resolution:
    path = _runtime(name, ".duplicate-ip-resolution.json")
    if not path.exists():
        return Resolution()
    value = config.read_json(path)
    try:
        # v1.3.0's result cannot grant access. Retain the conflict attempt count.
        if "pending" in value:
            return Resolution(attempts=value["attempts"])
        value["duplicates"] = tuple(value["duplicates"])
        result = Resolution(**value)
        if (
            type(result.attempts) is int
            and result.attempts >= 0
            and type(result.due) is int
            and result.due >= 0
            and result.status in {"checking", "online", "blocked", "resolving"}
        ):
            return result
    except (KeyError, TypeError, ValueError):
        pass
    raise VpnError("Invalid duplicate IP resolution state.")


def save(name: str, resolution: Resolution) -> None:
    config.write_json(_runtime(name, ".duplicate-ip-resolution.json"), asdict(resolution))


def clear(name: str) -> None:
    _runtime(name, ".duplicate-ip-resolution.json").unlink(missing_ok=True)


def retry_delay(attempts: int) -> int:
    return DELAYS[min(attempts, len(DELAYS)) - 1]


def record_check(now: int) -> None:
    config.write_json(config.RUNTIME_DIR / "duplicate-ip-check.json", now + MONITOR_SECONDS)


def next_check() -> int:
    path = config.RUNTIME_DIR / "duplicate-ip-check.json"
    return config.read_json(path) if path.exists() else 0


def report(name: str, *, active: bool = True) -> dict[str, Any]:
    value = enabled(name)
    resolution = (
        state(name) if value and active else Resolution(status="offline" if value else "off")
    )
    next_retry = None
    status = resolution.status
    if status == "resolving" and resolution.due > monotonic():
        status = "blocked"
    due = resolution.due or (next_check() if status in {"blocked", "resolving"} else 0)
    if due:
        next_retry = datetime.fromtimestamp(time() + max(0, due - monotonic()), UTC)
    return {
        "enabled": value,
        "status": status,
        "pending": status in {"blocked", "resolving"},
        "attempts": resolution.attempts,
        "max_attempts": None,
        "duplicates": list(resolution.duplicates),
        "reason": resolution.reason,
        "next_retry": next_retry.isoformat() if next_retry else None,
    }


def _profile_order(name: str) -> tuple[float, str]:
    number = search(r"[0-9]+", name)
    return (int(number[0]) if number else float("inf"), name)


def keeps_connection(group: list[str]) -> str:
    starts = {name: started_at(name) for name in group}
    if any(start is None for start in starts.values()):
        return min(group, key=_profile_order)
    return min(group, key=lambda name: (starts[name], _profile_order(name)))
