"""Persistent preferences for scheduled reconnects."""

import re
from datetime import UTC, datetime
from pathlib import Path

from vpn_manager import config
from vpn_manager.errors import InputError, VpnError
from vpn_manager.services.profiles import resource_name

PRESETS = (
    ("30m", "30 minutes"),
    ("1h", "1 hour"),
    ("3h", "3 hours"),
    ("6h", "6 hours"),
    ("12h", "12 hours"),
    ("24h", "24 hours"),
)
WARNING = "A scheduled restart can interrupt active sessions. The public IP may stay the same."
# Stay within the range of UTC datetimes used for displaying deadlines.
MAX_SECONDS = int((datetime.max.replace(tzinfo=UTC) - datetime.now(UTC)).total_seconds())


def parse(value: str) -> int:
    if value == "off":
        return 0
    match = re.fullmatch(r"([0-9]+)([mh])", value)
    if not match:
        raise InputError("Use off or a positive interval in minutes (m) or hours (h).")
    digits = match[1].lstrip("0")
    if not digits or len(digits) > len(str(MAX_SECONDS)):
        raise InputError("The reconnect interval is out of range.")
    seconds = int(digits) * (60 if match[2] == "m" else 3600)
    if seconds > MAX_SECONDS:
        raise InputError("The reconnect interval is out of range.")
    return seconds


def describe(seconds: int) -> str:
    if not seconds:
        return "Off"
    if seconds % 3600 == 0:
        quantity, unit = seconds // 3600, "hour"
    else:
        quantity, unit = seconds // 60, "minute"
    return f"Every {quantity} {unit}{'s' if quantity != 1 else ''}"


def _path(name: str) -> Path:
    return config.STATE_DIR / (resource_name(name) + ".schedule.json")


def interval(name: str) -> int:
    path = _path(name)
    if not path.exists():
        return 0
    value = config.read_json(path)
    if type(value) is not int or value <= 0 or value % 60 or value > MAX_SECONDS:
        raise VpnError("Invalid scheduled reconnect setting.")
    return value


def save(name: str, seconds: int) -> None:
    path = _path(name)
    if seconds:
        config.write_json(path, seconds)
    elif path.exists():
        path.unlink()
        config.sync_directory(path.parent)
