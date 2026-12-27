from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from vpn_manager import config
from vpn_manager.errors import InputError, VpnError
from vpn_manager.linux import namespace, probes, systemd
from vpn_manager.linux.socks import LOOPBACK
from vpn_manager.services import duplicate_ip
from vpn_manager.services.profiles import Profile, ProfileStore, resource_name
from vpn_manager.wg_config import validate_proxy_port


def proxy_units(name: str) -> tuple[str, str]:
    resource_name(name)
    return f"vpn-manager-proxy@{name}.service", f"vpn-manager-socks@{name}.service"


def _environment_file(name: str) -> Path:
    resource_name(name)
    return config.RUNTIME_DIR / (name + ".proxy")


def requested(name: str) -> bool:
    return _environment_file(name).exists()


def _permit(name: str) -> Path:
    return _environment_file(name).with_suffix(".proxy-allowed")


def permitted(name: str) -> bool:
    return _permit(name).exists()


def revoke(name: str) -> None:
    _permit(name).unlink(missing_ok=True)


def hold(name: str) -> None:
    """Stop public ingress and its sessions, keeping the private probe relay available."""
    revoke(name)
    host, _ = proxy_units(name)
    if systemd.service_state(host) not in {"inactive", "failed"}:
        systemd.stop_for_recovery(host)


def publish(profile: Profile) -> None:
    name = profile.name
    if not requested(name):
        return
    if not permitted(name):
        config.write_file(_permit(name), "allowed\n")
    try:
        systemd.change_services("start", proxy_units(name)[0])
    except (OSError, VpnError):
        hold(name)
        raise


def url(profile: Profile) -> str | None:
    return f"socks5://{LOOPBACK}:{profile.port}" if profile.port is not None else None


def record_request(profile: Profile) -> None:
    config.write_file(_environment_file(profile.name), f"PROXY_PORT={profile.port}\n")


def start(profile: Profile, *, before_publish: Callable[[], None] | None = None) -> None:
    if profile.port is None:
        raise InputError("Atur port dengan vpn proxy add sebelum menyalakan proxy.")
    name = resource_name(profile.name)
    if not namespace.link_is_up(name) or not probes.route_guard_present(name):
        raise VpnError("Tunnel atau perlindungan rute belum aktif. Jalankan vpn restart.")
    environment = _environment_file(profile.name)
    previous_request = environment.exists()
    record_request(profile)
    try:
        host, relay = proxy_units(profile.name)
        if not duplicate_ip.enabled(profile.name):
            if before_publish is not None:
                before_publish()
            publish(profile)
        elif not permitted(profile.name) or systemd.service_state(host) != "active":
            hold(profile.name)
            systemd.change_services("start", relay)
    except VpnError:
        if not previous_request:
            environment.unlink(missing_ok=True)
        systemd.change_services("stop", *proxy_units(profile.name))
        raise VpnError("Proxy gagal dinyalakan. Periksa port lokal dan vpn logs.") from None


def stop(name: str) -> None:
    clear_request(name)
    systemd.change_services("stop", *proxy_units(name))


def clear_request(name: str) -> None:
    revoke(name)
    _environment_file(name).unlink(missing_ok=True)


def set_port(store: ProfileStore, previous: Profile, port: str) -> Profile:
    candidate = replace(previous, port=validate_proxy_port(port))
    store.validate_conflicts(candidate, port_only=True)
    if candidate.port == previous.port:
        return previous
    was_requested = requested(previous.name)
    if was_requested:
        stop(previous.name)
    try:
        store.save(candidate)
        if was_requested:
            start(candidate)
    except (OSError, VpnError):
        store.save(previous)
        if was_requested:
            start(previous)
        raise VpnError("Port gagal diganti. Pengaturan sebelumnya dipulihkan.") from None
    return candidate
