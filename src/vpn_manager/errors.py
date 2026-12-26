from enum import StrEnum


class ReconnectIssue(StrEnum):
    TUNNEL = "Tunnel service unavailable"
    LINK = "Tunnel link down"
    ROUTE = "Route protection unverified"
    DNS = "Tunnel DNS unavailable"
    PEER = "Tunnel peer unreachable"
    PROXY = "SOCKS5 unavailable"
    STOP = "Previous service stop incomplete"
    START = "Reconnect start failed"
    KEY = "Private key in use"
    CONFIG = "Profile configuration invalid"
    RECOVERY = "Profile recovery pending"
    IP = "Public IP unverified"
    IP_MISMATCH = "Tunnel and SOCKS5 IPs differ"


class VpnError(Exception):
    """A safe message that can be returned to an unprivileged user."""

    exit_code = 1


class InputError(VpnError):
    exit_code = 2


class PermissionError(VpnError):
    exit_code = 3


class BusyError(VpnError):
    exit_code = 4


class KeyConflictError(BusyError):
    """A different active profile owns the client key."""


class InvalidProfileError(VpnError):
    """The saved configuration needs intervention before reconnecting."""


class ServiceStopError(VpnError):
    """The previous service processes could not be confirmed stopped."""


class EndpointResolutionError(VpnError):
    """The configured endpoint hostname has no usable answer."""
