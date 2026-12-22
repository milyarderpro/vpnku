class VpnError(Exception):
    """A safe message that can be returned to an unprivileged user."""

    exit_code = 1


class InputError(VpnError):
    exit_code = 2


class PermissionError(VpnError):
    exit_code = 3


class BusyError(VpnError):
    exit_code = 4
