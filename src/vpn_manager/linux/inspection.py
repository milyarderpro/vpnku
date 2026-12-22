"""Local observations shared by diagnostic commands."""

from ipaddress import ip_address
from pathlib import Path

from vpn_manager.errors import VpnError
from vpn_manager.linux.commands import executable, run

RESOLVER_FILE = Path("/etc/resolv.conf")


def read_lines(arguments: list[str]) -> list[str] | None:
    if not executable(arguments[0]):
        return None
    try:
        result = run(arguments, check=False, timeout_seconds=3)
        if not result.returncode and not result.stderr:
            return result.stdout.decode("utf-8").splitlines()
    except (VpnError, UnicodeError):
        pass
    return None


def dns_state() -> str:
    try:
        lines = RESOLVER_FILE.read_text(encoding="utf-8").splitlines()
        servers = []
        for line in lines:
            fields = line.split("#", 1)[0].split()
            if fields and fields[0] == "nameserver":
                servers.append(ip_address(fields[1]))
    except (OSError, UnicodeError, IndexError, ValueError):
        return "unknown"
    if not servers:
        return "unconfigured"
    return "local_resolver" if any(server.is_loopback for server in servers) else "configured"
