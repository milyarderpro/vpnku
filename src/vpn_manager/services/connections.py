from collections.abc import Callable
from dataclasses import dataclass, replace
from ipaddress import ip_address
from pathlib import Path
from typing import Any

from vpn_manager import config
from vpn_manager.errors import (
    BusyError,
    EndpointResolutionError,
    InvalidProfileError,
    KeyConflictError,
    VpnError,
)
from vpn_manager.linux import main_guard, namespace, systemd, wireguard
from vpn_manager.linux.commands import run
from vpn_manager.services import duplicate_ip, proxy
from vpn_manager.services.profiles import (
    PROFILE_NAME,
    RESOURCE_PREFIX,
    Profile,
    ProfileStore,
    resource_name,
)
from vpn_manager.wg_config import parse_wireguard


def network_unit(name: str) -> str:
    resource_name(name)
    return f"vpn-manager@{name}.service"


def activation_lock() -> Path:
    # The systemd worker cannot take the CLI change lock while the CLI waits for it.
    return config.RUNTIME_DIR / "wireguard-activation.lock"


def check_key_available(profile: Profile, *, main: bool = False) -> None:
    """Check live client identities, including a device left by incomplete recovery."""
    public_key = wireguard.client_public_key(profile.wireguard.private_key)
    if profile.key_id is not None and profile.key_id != public_key:
        raise InvalidProfileError("Saved WireGuard private key does not match its public identity.")
    identity = public_key.encode("ascii")
    command = ["wg", "show", "all", "public-key"]
    current_device = main_guard.DEVICE if main else resource_name(profile.name)
    for line in run(command).stdout.splitlines():
        device, _, key = line.partition(b"\t")
        if key != identity:
            continue
        name = device.decode("ascii", errors="replace")
        if name == main_guard.DEVICE and not main:
            from vpn_manager.services import main_vpn

            state = main_vpn.current()
            raise KeyConflictError(
                f"Private key is already active on {state.profile if state else 'the main VPN'}."
            )
        other = name.removeprefix(RESOURCE_PREFIX)
        if (
            name != current_device
            and name.startswith(RESOURCE_PREFIX)
            and PROFILE_NAME.fullmatch(other)
        ):
            raise KeyConflictError(f"Private key is already active on {other}.")

    for path in sorted(namespace.NETNS_DIR.glob(RESOURCE_PREFIX + "*")):
        other = path.name.removeprefix(RESOURCE_PREFIX)
        if path.name == current_device or not PROFILE_NAME.fullmatch(other):
            continue
        result = run(["ip", "netns", "exec", path.name, *command], check=False)
        if result.returncode and path.exists():
            raise VpnError("Cannot verify WireGuard private key use in a profile namespace.")
        if path.name.encode("ascii") + b"\t" + identity in result.stdout.splitlines():
            raise KeyConflictError(f"Private key is already active on {other}.")


def _wanted_file(name: str) -> Path:
    resource_name(name)
    return config.RUNTIME_DIR / (name + ".wanted")


def requested(name: str) -> bool:
    return _wanted_file(name).exists()


def inspect(profile: Profile) -> dict[str, Any]:
    unit_state = systemd.service_state(network_unit(profile.name))
    link_up = namespace.link_is_up(resource_name(profile.name))
    return {
        **profile.public(),
        "desired_up": requested(profile.name),
        "tunnel_unit": unit_state,
        "tunnel_link": "up" if link_up else "down",
    }


def start(
    profile: Profile,
    *,
    start_proxy: bool = True,
    retain_proxy_request: bool = False,
    rotate_endpoint: bool = False,
    start_proxy_service: Callable[[Profile], None] | None = None,
) -> None:
    name = profile.name
    unit = network_unit(name)
    was_active = systemd.service_state(unit) == "active"
    if profile.port is not None and start_proxy and retain_proxy_request:
        proxy.record_request(profile)
    config.write_file(_wanted_file(name), "reconnect\n" if rotate_endpoint else "up\n")
    systemd.change_services("start", unit)
    if profile.port is not None and start_proxy:
        try:
            (start_proxy_service or proxy.start)(profile)
        except VpnError:
            if not was_active:
                systemd.change_services("stop", unit)
            raise


def stop(name: str) -> None:
    _wanted_file(name).unlink(missing_ok=True)
    try:
        proxy.stop(name)
    finally:
        systemd.change_services("stop", network_unit(name))


def restart(
    profile: Profile,
    *,
    retain_proxy_request: bool = False,
    start_proxy_service: Callable[[Profile], None] | None = None,
) -> None:
    start_proxy = proxy.requested(profile.name) or not requested(profile.name)
    stop(profile.name)
    start(
        profile,
        start_proxy=start_proxy,
        retain_proxy_request=retain_proxy_request,
        start_proxy_service=start_proxy_service,
    )


def _assert_stopped(name: str) -> None:
    units = (network_unit(name), *proxy.proxy_units(name))
    if any(systemd.service_state(unit) not in {"inactive", "failed"} for unit in units):
        raise VpnError("Unit profil masih berjalan atau sedang berhenti.")
    if namespace.namespace_exists(resource_name(name)):
        raise VpnError("Ruang jaringan profil masih ada.")


def require_offline(name: str) -> None:
    if requested(name):
        raise BusyError("Disconnect the profile before deleting it.")
    try:
        _assert_stopped(name)
    except VpnError:
        raise BusyError(
            "Cannot verify that the profile is offline. Refresh the dashboard."
        ) from None


def _stop_for_replacement(name: str) -> None:
    # Keep the request markers through both replacement and rollback.
    systemd.change_services("stop", *proxy.proxy_units(name), network_unit(name))
    _assert_stopped(name)


def _restore_and_stop(store: ProfileStore, name: str, *, stop_services: bool) -> Profile:
    # Restore the file independently, even if systemd cannot stop the candidate.
    previous = None
    try:
        previous = store.restore_previous(name)
    except (OSError, VpnError):
        file_status = "Salinan lama masih disimpan, tetapi berkas profil belum pulih."
    else:
        file_status = "Berkas konfigurasi sebelumnya dipulihkan."

    if stop_services:
        try:
            _stop_for_replacement(name)
        except (OSError, VpnError):
            raise VpnError(
                f"{file_status} Layanan pengganti mungkin masih aktif. "
                "Periksa vpn logs, lalu coba vpn down lagi."
            ) from None
    if previous is None:
        raise VpnError(f"{file_status} Periksa penyimpanan, lalu coba vpn down lagi.") from None
    return previous


def recover_replacement(store: ProfileStore, name: str) -> None:
    """Finish a pending rollback on explicit down, leaving the profile stopped."""
    _restore_and_stop(store, name, stop_services=True)
    _wanted_file(name).unlink(missing_ok=True)
    proxy.clear_request(name)
    _finish_replacement(store, name)


def _finish_replacement(store: ProfileStore, name: str) -> None:
    try:
        store.finish_replacement(name)
    except OSError:
        raise VpnError(
            "Berkas profil tersimpan, tetapi penutupan catatan pemulihan gagal. "
            "Periksa penyimpanan dan vpn info."
        ) from None


def replace_config(
    store: ProfileStore,
    previous: Profile,
    data: bytes,
    verify: Callable[[Profile, bool], bool],
) -> Profile:
    candidate = replace(previous, wireguard=parse_wireguard(data), key_id=None)
    state = prepare_replacement(store, candidate)
    # The legacy command retries a requested proxy even if its unit was down.
    if state.active and state.proxy_requested:
        state = replace(state, proxy_unit="active")
    return replace_profile(store, previous, candidate, state, verify)


@dataclass(frozen=True)
class ReplacementState:
    tunnel_unit: str
    proxy_unit: str | None
    proxy_requested: bool

    @property
    def active(self) -> bool:
        return self.tunnel_unit == "active"

    @property
    def proxy_active(self) -> bool:
        return self.active and self.proxy_requested and self.proxy_unit == "active"


def prepare_replacement(store: ProfileStore, candidate: Profile) -> ReplacementState:
    if candidate.replacement_pending:
        raise BusyError("Finish profile recovery with vpn down before changing this profile.")
    store.validate_conflicts(candidate)
    state = systemd.service_state(network_unit(candidate.name))
    if state not in {"active", "inactive", "failed"}:
        raise VpnError("Layanan profil sedang berubah. Coba lagi setelah status stabil.")
    active = state == "active"
    requested = proxy.requested(candidate.name)
    proxy_state = None
    if candidate.port is not None:
        proxy_state = systemd.service_state(proxy.proxy_units(candidate.name)[0])
    if (
        active
        and requested
        and proxy_state is not None
        and proxy_state not in {"active", "inactive", "failed"}
    ):
        raise BusyError("The proxy service is changing state. Retry after it settles.")
    if active:
        check_key_available(candidate)
    return ReplacementState(state, proxy_state, requested)


def replace_profile(
    store: ProfileStore,
    previous: Profile,
    candidate: Profile,
    state: ReplacementState,
    verify: Callable[[Profile, bool], bool],
) -> Profile:
    restore_proxy = state.proxy_active or (
        state.proxy_requested and duplicate_ip.enabled(previous.name)
    )
    store.begin_replacement(previous, candidate)
    try:
        if state.active:
            _stop_for_replacement(previous.name)
        else:
            _assert_stopped(previous.name)
    except (OSError, VpnError):
        raise VpnError(
            "Penggantian belum dimulai. Konfigurasi lama tersimpan, tetapi penghentian "
            "layanan lama belum terkonfirmasi. Periksa vpn logs dan coba vpn down."
        ) from None
    try:
        candidate = store.save(candidate)
        if state.active:
            start(candidate, start_proxy=restore_proxy)
            if not verify(candidate, restore_proxy):
                raise VpnError("Koneksi pengganti belum terverifikasi.")
    except (OSError, VpnError):
        restored = _restore_and_stop(store, previous.name, stop_services=state.active)
        if state.active:
            try:
                start(restored, start_proxy=restore_proxy)
            except (OSError, VpnError):
                raise VpnError(
                    "Berkas konfigurasi sebelumnya dipulihkan, tetapi layanan lama belum "
                    "berhasil dinyalakan. Periksa vpn logs dan coba vpn down."
                ) from None
            try:
                verified = verify(restored, restore_proxy)
            except (OSError, VpnError):
                verified = False
            if not verified:
                raise VpnError(
                    "Berkas konfigurasi sebelumnya dipulihkan dan layanan lama dinyalakan. "
                    "Koneksi lama belum terverifikasi. Periksa vpn logs dan coba vpn down."
                ) from None
        _finish_replacement(store, previous.name)
        restored_status = " Koneksi lama terverifikasi." if state.active else ""
        raise VpnError(
            "Penggantian gagal. Konfigurasi sebelumnya dipulihkan." + restored_status
        ) from None
    _finish_replacement(store, previous.name)
    return candidate


def _profile_endpoint(profile: Profile, *, rotate: bool = False) -> str:
    settings = profile.wireguard
    host, port = settings.endpoint_host, settings.endpoint_port
    cache = config.STATE_DIR / (resource_name(profile.name) + ".endpoint.json")
    previous = None
    if cache.exists():
        try:
            record = config.read_json(cache)
            if record["host"] == host and record["port"] == port:
                address = ip_address(record["address"])
                if wireguard.usable_dns_address(address):
                    previous = str(address)
        except (KeyError, TypeError, ValueError, VpnError):
            pass
    try:
        addresses = wireguard.endpoint_addresses(host)
    except VpnError as error:
        if previous is None:
            raise EndpointResolutionError(str(error)) from None
        return wireguard.format_endpoint(previous, port)
    address = addresses[0]
    if rotate and previous in addresses:
        ordered = sorted(addresses)
        address = ordered[(ordered.index(previous) + 1) % len(ordered)]
    if host != address:
        config.write_json(cache, {"host": host, "port": port, "address": address})
    return wireguard.format_endpoint(address, port)


def setup_network(profile: Profile) -> None:
    with config.change_lock(activation_lock()):
        check_key_available(profile)
        proxy.revoke(profile.name)
        try:
            rotate = _wanted_file(profile.name).read_text() == "reconnect\n"
        except FileNotFoundError:
            rotate = False
        endpoint = _profile_endpoint(profile, rotate=rotate)
        namespace.create_namespace(resource_name(profile.name), profile.wireguard, endpoint)
        duplicate_ip.record_start(profile.name)
