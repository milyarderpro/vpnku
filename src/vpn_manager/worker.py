import os
import sys

from vpn_manager import config
from vpn_manager.errors import VpnError
from vpn_manager.linux.namespace import remove_namespace
from vpn_manager.services.connections import setup_network
from vpn_manager.services.profiles import ProfileStore, resource_name


def main() -> int:
    if os.geteuid() != 0 or len(sys.argv) != 3 or sys.argv[1] not in {"network-up", "network-down"}:
        return 2
    action, profile = sys.argv[1:]
    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    try:
        if action == "network-up":
            setup_network(ProfileStore().get(profile))
            print("VPN Manager: jaringan siap.")
        else:
            remove_namespace(resource_name(profile))
            print("VPN Manager: jaringan dibersihkan.")
    except (VpnError, OSError):
        if action == "network-up":
            print("VPN Manager: pengaturan jaringan gagal.", file=sys.stderr)
        else:
            print("VPN Manager: pembersihan gagal.", file=sys.stderr)
        return 1
    return 0
