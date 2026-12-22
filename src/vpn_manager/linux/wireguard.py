import ipaddress

from vpn_manager.errors import VpnError
from vpn_manager.linux.commands import run
from vpn_manager.wg_config import WireGuardConfig


def resolve_endpoint(wireguard: WireGuardConfig) -> str:
    host = wireguard.endpoint_host
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        result = run(["getent", "ahosts", host], check=False)
        if result.returncode or not result.stdout.strip():
            raise VpnError("Nama endpoint tidak ditemukan. Periksa berkas dan DNS host.") from None
        address = ipaddress.ip_address(result.stdout.split()[0].decode("ascii"))
    hostname = f"[{address}]" if address.version == 6 else str(address)
    return f"{hostname}:{wireguard.endpoint_port}"
