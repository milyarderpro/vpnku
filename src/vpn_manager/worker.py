import asyncio
import os
import pwd
import sys
import time

from vpn_manager import config
from vpn_manager.errors import BusyError, EndpointResolutionError, VpnError
from vpn_manager.linux import direct, namespace, socks
from vpn_manager.services import automatic, exclusions, main_vpn, recovery
from vpn_manager.services.connections import setup_network
from vpn_manager.services.profiles import ProfileStore, resource_name, validate_profile_name
from vpn_manager.wg_config import validate_proxy_port


def _network(action: str, profile: str) -> None:
    if os.geteuid() != 0:
        raise VpnError("VPN Manager: pengaturan jaringan gagal.")
    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    if action == "network-up":
        setup_network(ProfileStore().get(profile))
        print("VPN Manager: jaringan siap.")
    else:
        namespace.remove_namespace(resource_name(profile))
        print("VPN Manager: jaringan dibersihkan.")


def _proxy(action: str, profile: str, arguments: list[str]) -> None:
    if os.geteuid() == 0 or os.geteuid() != pwd.getpwnam("vpn-manager").pw_uid:
        raise VpnError("VPN Manager: proxy gagal.")
    if action == "socks-host" and len(arguments) == 1:
        port = validate_proxy_port(arguments[0])
        asyncio.run(socks.run_until_stopped(socks.serve_host(profile, port)))
    elif action == "socks-namespace" and not arguments:
        asyncio.run(socks.run_until_stopped(socks.serve_namespace(profile)))
    else:
        raise VpnError("VPN Manager: proxy gagal.")


def _recovery(action: str, arguments: list[str]) -> int:
    expected = 1 if action == "recover-timer" else 0
    if os.geteuid() != 0 or len(arguments) != expected:
        return 2
    try:
        if action == "recover-lan":
            main_vpn.boot_lan()
            return 0
        if recovery.restore_pending(arguments[0] if arguments else None):
            print("VPN Manager: recovery completed.")
        if action == "recover-boot" and main_vpn.boot():
            print("VPN Manager: main VPN firewall ready.")
    except (VpnError, OSError):
        print("VPN Manager: recovery failed. Check the local console.", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] in {"recover-boot", "recover-lan", "recover-timer"}:
        return _recovery(sys.argv[1], sys.argv[2:])
    if len(sys.argv) < 3:
        return 2
    action, profile, *arguments = sys.argv[1:]
    if action == "direct-cleanup":
        if os.geteuid() != 0 or arguments or not direct.NAME.fullmatch(profile):
            return 2
        try:
            exclusions.cleanup(profile)
        except (VpnError, OSError):
            print("VPN Manager: Direct cleanup pending.", file=sys.stderr)
            return 1
        return 0
    try:
        validate_profile_name(profile)
        if action == "automatic" and not arguments and os.geteuid() == 0:
            for delay in (0, 0.5, 1, 2):
                if delay:
                    time.sleep(delay)
                try:
                    automatic.tick(profile)
                except BusyError:
                    continue
                break
        elif action in {"network-up", "network-down"} and not arguments:
            _network(action, profile)
        elif action in {"socks-host", "socks-namespace"}:
            _proxy(action, profile, arguments)
        else:
            return 2
    except (VpnError, OSError, KeyError) as error:
        messages = {
            "automatic": "VPN Manager: automatic connection check failed.",
            "network-up": "VPN Manager: pengaturan jaringan gagal.",
            "network-down": "VPN Manager: pembersihan gagal.",
        }
        message = messages.get(action, "VPN Manager: proxy gagal.")
        if (
            action == "automatic"
            and isinstance(error, VpnError)
            or (action == "network-up" and isinstance(error, BusyError))
        ):
            print(str(error), file=sys.stderr)
        if str(error) in socks.PROXY_FAILURE_MESSAGES:
            message = str(error)
        elif action == "network-up" and isinstance(error, EndpointResolutionError):
            message = "VPN Manager: endpoint DNS failed."
        print(message, file=sys.stderr)
        return 1
    return 0
