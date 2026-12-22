from dataclasses import replace
from pathlib import Path
from typing import Any

from vpn_manager import config
from vpn_manager.errors import VpnError
from vpn_manager.linux import namespace, systemd, wireguard
from vpn_manager.services.profiles import Profile, ProfileStore, resource_name
from vpn_manager.wg_config import parse_wireguard


def network_unit(name: str) -> str:
    return f"vpn-manager@{name}.service"


def _wanted_file(name: str) -> Path:
    resource_name(name)
    return config.RUNTIME_DIR / (name + ".wanted")


def requested(name: str) -> bool:
    return _wanted_file(name).exists()


def inspect(profile: Profile) -> dict[str, Any]:
    unit_state = systemd.service_state(network_unit(profile.name))
    link_up = namespace.link_is_up(resource_name(profile.name))
    return {
        **profile.public(), "desired_up": requested(profile.name), "tunnel_unit": unit_state,
        "tunnel_link": "up" if link_up else "down",
    }


def start(name: str) -> None:
    config.write_file(_wanted_file(name), "up\n")
    systemd.change_services("start", network_unit(name))


def stop(name: str) -> None:
    _wanted_file(name).unlink(missing_ok=True)
    systemd.change_services("stop", network_unit(name))


def restart(name: str) -> None:
    stop(name)
    start(name)


def replace_config(store: ProfileStore, previous: Profile, data: bytes) -> Profile:
    candidate = replace(previous, wireguard=parse_wireguard(data))
    store.validate_conflicts(candidate)
    is_active = systemd.service_state(network_unit(previous.name)) == "active"
    if is_active:
        stop(previous.name)
    try:
        store.save(candidate)
        if is_active:
            start(candidate.name)
    except (OSError, VpnError):
        try:
            if is_active:
                stop(previous.name)
            store.save(previous)
            if is_active:
                start(previous.name)
        except (OSError, VpnError):
            raise VpnError("Penggantian gagal dan pemulihan belum lengkap. Periksa vpn logs.") from None
        raise VpnError("Penggantian gagal. Konfigurasi sebelumnya dipulihkan.") from None
    return candidate


def setup_network(profile: Profile) -> None:
    endpoint = wireguard.resolve_endpoint(profile.wireguard)
    namespace.create_namespace(resource_name(profile.name), profile.wireguard, endpoint)
