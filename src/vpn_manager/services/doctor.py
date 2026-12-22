import json
import platform
from pathlib import Path
from typing import Any

from vpn_manager.errors import VpnError
from vpn_manager.linux.commands import executable, run

REQUIRED_PROGRAMS = {
    "python3": "python3",
    "ip": "iproute2",
    "ss": "iproute2",
    "systemctl": "systemd",
    "sudo": "sudo",
    "wg": "wireguard-tools",
    "nft": "nftables",
    "curl": "curl",
    "microsocks": "microsocks",
}
ADMIN_PORTS = {22, 3389, 5900, 5901, 6080}


def _read_lines(arguments: list[str]) -> list[str] | None:
    if not executable(arguments[0]):
        return None
    try:
        result = run(arguments, check=False, timeout_seconds=3)
    except VpnError:
        return None
    if result.returncode or result.stderr:
        return None
    return result.stdout.decode("utf-8", errors="replace").splitlines()


def _route_summary(family: str) -> dict[str, Any] | None:
    lines = _read_lines(["ip", "-j", family, "route", "show", "table", "all"])
    if lines is None:
        return None
    try:
        routes = json.loads("".join(lines))
    except ValueError:
        return None
    return {
        "routes": len(routes),
        "default_routes": sum(route.get("dst") == "default" for route in routes),
    }


def _dns_summary() -> str:
    try:
        resolver = Path("/etc/resolv.conf").read_text(encoding="utf-8")
    except OSError:
        return "unknown"
    servers = [line.split()[1] for line in resolver.splitlines()
               if line.startswith("nameserver ") and len(line.split()) > 1]
    if not servers:
        return "unconfigured"
    if any(server.startswith("127.") or server == "::1" for server in servers):
        return "local_resolver"
    return "configured"


def _occupied_ports() -> set[int] | None:
    listeners = _read_lines(["ss", "-H", "-lntu"])
    if listeners is None:
        return None
    ports = set()
    for listener in listeners:
        fields = listener.split()
        if len(fields) >= 5:
            port = fields[4].rsplit(":", 1)[-1]
            if port.isdecimal():
                ports.add(int(port))
    return ports


def _service(name: str) -> str:
    lines = _read_lines(["systemctl", "show", "--property=ActiveState", "--value", name])
    return lines[0] if lines and lines[0] in {"active", "inactive", "failed"} else "unknown"


def diagnose() -> dict[str, Any]:
    """Summarize read-only checks without addresses, rules, identities or raw output."""
    try:
        release = platform.freedesktop_os_release()
    except OSError:
        release = {}
    missing = sorted({package for program, package in REQUIRED_PROGRAMS.items()
                      if not executable(program)})
    namespace = Path("/proc/self/ns/net").exists() and Path("/proc/sys/user").exists()
    wireguard = Path("/sys/module/wireguard").exists() or bool(
        _read_lines(["modinfo", "-F", "name", "wireguard"])
    )
    ports = _occupied_ports()
    firewall = _read_lines(["nft", "list", "tables"])
    hints = []
    if missing:
        hints.append("Pasang paket yang kurang dengan sudo apt install " + " ".join(missing))
    if not wireguard:
        hints.append("Periksa dukungan modul WireGuard pada kernel Ubuntu.")
    if not namespace:
        hints.append("Gunakan lingkungan Ubuntu yang mendukung network namespace.")
    if firewall is None:
        hints.append("Jalankan sudo vpn doctor bila perlu membaca ringkasan firewall.")
    if (release.get("ID"), release.get("VERSION_ID")) != ("ubuntu", "24.04"):
        hints.append("Platform yang ditargetkan adalah Ubuntu 24.04.")
    return {
        "os": release.get("PRETTY_NAME", "unknown"),
        "wireguard": "available" if wireguard else "unknown",
        "network_namespace": "detected" if namespace else "unknown",
        "missing_packages": missing,
        "ipv4": _route_summary("-4"),
        "ipv6": _route_summary("-6"),
        "dns": _dns_summary(),
        "firewall_tables": len(firewall) if firewall is not None else None,
        "docker": _service("docker.service"),
        "tailscale": _service("tailscaled.service"),
        "admin_services": {name: _service(name + ".service") for name in ("ssh", "xrdp")},
        "occupied_ports": sorted(ports) if ports is not None else None,
        "admin_ports": sorted(ports & ADMIN_PORTS) if ports is not None else None,
        "hints": hints,
    }
