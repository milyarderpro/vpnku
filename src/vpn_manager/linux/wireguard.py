import ipaddress

from vpn_manager.errors import VpnError
from vpn_manager.linux.commands import run
from vpn_manager.wg_config import WireGuardConfig

TRANSPORT_MARK = "0x76500000"


def endpoint_addresses(host: str) -> tuple[str, ...]:
    try:
        return (str(ipaddress.ip_address(host)),)
    except ValueError:
        pass
    result = run(["getent", "ahosts", host], check=False)
    addresses = {}
    for line in result.stdout.splitlines() if not result.returncode else ():
        try:
            address = ipaddress.ip_address(line.split()[0].decode("ascii"))
        except (IndexError, UnicodeError, ValueError):
            continue
        if not (address.is_loopback or address.is_multicast or address.is_unspecified
                or address.is_link_local or address.is_reserved):
            addresses[str(address)] = None
    if not addresses:
        raise VpnError("Nama endpoint tidak ditemukan. Periksa berkas dan DNS host.")
    return tuple(addresses)


def format_endpoint(address: str, port: int) -> str:
    hostname = f"[{address}]" if ":" in address else address
    return f"{hostname}:{port}"


def resolve_endpoint(wireguard: WireGuardConfig) -> str:
    return format_endpoint(endpoint_addresses(wireguard.endpoint_host)[0], wireguard.endpoint_port)
