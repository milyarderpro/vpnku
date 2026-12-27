"""Settings, connection order and retry state for duplicate IP resolution."""

from dataclasses import asdict, dataclass, replace
from pathlib import Path
from time import monotonic_ns
from typing import Any

from vpn_manager import config
from vpn_manager.errors import VpnError
from vpn_manager.services.profiles import PROFILE_NAME, RESOURCE_PREFIX, resource_name

LIMIT = 3
WARNING = (
    "Active sessions on this profile may be interrupted up to three times per conflict. "
    "A different public IP is not guaranteed."
)
SETTING_SUFFIX = ".duplicate-ip.json"
RESOLUTION_SUFFIX = ".duplicate-ip-resolution.json"


@dataclass(frozen=True)
class Resolution:
    pending: bool = False
    attempts: int = 0
    status: str = "waiting"
    duplicates: tuple[str, ...] = ()


def _setting(name: str) -> Path:
    return config.STATE_DIR / (resource_name(name) + SETTING_SUFFIX)


def _runtime(name: str, suffix: str) -> Path:
    return config.RUNTIME_DIR / (resource_name(name) + suffix)


def enabled(name: str) -> bool:
    path = _setting(name)
    if not path.exists():
        return False
    if config.read_json(path) is not True:
        raise VpnError("Invalid Auto Resolve Duplicate IP setting.")
    return True


def save_setting(name: str, value: bool) -> None:
    path = _setting(name)
    if value:
        config.write_json(path, True)
    elif path.exists():
        path.unlink()
        config.sync_directory(path.parent)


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
    path = _runtime(name, RESOLUTION_SUFFIX)
    if not path.exists():
        return Resolution()
    value = config.read_json(path)
    try:
        value["duplicates"] = tuple(value["duplicates"])
        resolution = Resolution(**value)
        if (
            type(resolution.pending) is bool
            and type(resolution.attempts) is int
            and 0 <= resolution.attempts <= LIMIT
            and resolution.status in {"waiting", "unique", "unverified", "duplicate"}
        ):
            return resolution
    except (KeyError, TypeError, ValueError):
        pass
    raise VpnError("Invalid duplicate IP resolution state.")


def save(name: str, resolution: Resolution) -> None:
    config.write_json(_runtime(name, RESOLUTION_SUFFIX), asdict(resolution))


def clear(name: str) -> None:
    _runtime(name, RESOLUTION_SUFFIX).unlink(missing_ok=True)


def request_check(name: str) -> None:
    resolution = state(name)
    if not resolution.pending:
        save(name, replace(resolution, pending=True))


def enabled_profiles() -> list[str]:
    profiles = []
    for path in config.STATE_DIR.glob(RESOURCE_PREFIX + "*" + SETTING_SUFFIX):
        name = path.name.removesuffix(SETTING_SUFFIX).removeprefix(RESOURCE_PREFIX)
        if PROFILE_NAME.fullmatch(name) and not name.endswith("-"):
            profiles.append(name)
    return profiles


def report(name: str) -> dict[str, Any]:
    value = enabled(name)
    resolution = state(name) if value else Resolution(status="off")
    return {
        "enabled": value,
        "status": resolution.status,
        "pending": resolution.pending,
        "attempts": resolution.attempts,
        "max_attempts": LIMIT,
        "duplicates": list(resolution.duplicates),
    }


def assess(name: str, rows: list[dict[str, Any]], attempts: int) -> Resolution:
    """Choose only a later connection in a freshly verified duplicate group."""
    target = next(row for row in rows if row["profile"] == name)
    duplicates = tuple(sorted(target["duplicates"]))
    if target["tunnel_unit"] != "active":
        return Resolution(attempts=attempts, status="unverified", duplicates=duplicates)
    if target["uniqueness"] == "verified":
        return Resolution(attempts=attempts, status="unique")
    if not duplicates:
        return Resolution(attempts=attempts, status="unverified")
    if attempts >= LIMIT:
        return Resolution(attempts=attempts, status="duplicate", duplicates=duplicates)
    group = (name, *duplicates)
    starts = {member: started_at(member) for member in group}
    if any(value is None for value in starts.values()):
        return Resolution(attempts=attempts, status="unverified", duplicates=duplicates)
    oldest = min(group, key=lambda member: (starts[member], member))
    return Resolution(
        pending=name != oldest,
        attempts=attempts,
        status="duplicate",
        duplicates=duplicates,
    )
