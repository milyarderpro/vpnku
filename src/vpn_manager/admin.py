import argparse
import json
import os
import sys
from typing import Any

from vpn_manager import config
from vpn_manager.arguments import parse_arguments
from vpn_manager.errors import InputError, PermissionError, VpnError
from vpn_manager.linux import systemd
from vpn_manager.services import connections, health, main_preview, proxy, recovery
from vpn_manager.services.profiles import Profile, ProfileStore
from vpn_manager.wg_config import MAX_CONFIG_BYTES

READ_ACTIONS = {"list", "info", "status", "logs", "ip", "check", "ready", "proxy-list"}
CHANGE_ACTIONS = {
    "import", "label", "replace", "delete", "up", "down", "restart",
    "proxy-add", "proxy-start", "proxy-stop",
}

RECOVERY_ACTIONS = {"confirm", "rollback", "recovery"}


def check_owner() -> None:
    """Accept an installed owner's sudo request or a direct root invocation."""
    if os.geteuid() != 0:
        raise PermissionError("Operasi ini memerlukan akses admin VPN Manager.")
    caller = os.environ.get("SUDO_UID")
    if caller is not None and caller != str(config.owner_uid()):
        raise PermissionError("Hanya pemilik VPN Manager yang boleh menjalankan operasi ini.")


def _read_action(
    action: str, options: argparse.Namespace, store: ProfileStore
) -> tuple[dict[str, Any], int]:
    if action == "list":
        profiles = [profile.public() for profile in store.list()]
        if not options.json:
            for item in profiles:
                unit = connections.network_unit(item["profile"])
                item["tunnel_unit"] = systemd.service_state(unit)
        return {"profiles": profiles}, 0
    if action == "proxy-list":
        profiles = [
            {**profile.public(), "proxy": proxy.url(profile),
             "proxy_unit": systemd.service_state(proxy.proxy_units(profile.name)[0])}
            for profile in store.list() if profile.port is not None
        ]
        return {"profiles": profiles}, 0
    if action in {"status", "check"}:
        reports = health.measure_all(store.list(), unique=action == "check")
        host = health.inspect_host(check_ip=action == "status" and options.host_ip)
        result = {**host, "profiles": reports}
        if action == "check":
            summary, failed = health.summarize_duplicate_check(reports)
            result["duplicate_check"] = summary
            return result, int(failed)
        return result, int(host["host_ip_check"]["state"] == "failed")
    profile = store.get(options.profile)
    if action == "logs":
        units = (connections.network_unit(profile.name), *proxy.proxy_units(profile.name))
        if not options.json:
            return {**profile.public(), "entries": systemd.timeline(units)}, 0
        return {**profile.public(),
                "events": [event for unit in units for event in systemd.read_journal(unit)]}, 0
    if action == "ready" and options.unique:
        report = next(result for result in health.measure_all(store.list(), unique=True)
                      if result["profile"] == profile.name)
    else:
        report = health.measure(profile)
    needs_ready = action in {"ip", "ready"}
    return report, int(needs_ready and not report["ready"])


def _verify_replacement(profile: Profile, has_proxy: bool) -> bool:
    return health.measure(profile, require_proxy=has_proxy)["ready"]


def _change(
    action: str, options: argparse.Namespace, store: ProfileStore, data: bytes
) -> dict[str, Any]:
    if action == "import":
        return store.add(options.profile, data, options.label, options.port).public()
    profile = store.get(options.profile)
    if profile.replacement_pending:
        if action == "down":
            connections.recover_replacement(store, profile.name)
            return health.measure(store.get(profile.name))
        raise VpnError("Ada pemulihan profil tertunda. Jalankan vpn down untuk profil ini.")
    if action == "label":
        return store.relabel(profile.name, options.label).public()
    if action == "replace":
        return connections.replace_config(store, profile, data, _verify_replacement).public()
    if action == "delete":
        connections.stop(profile.name)
        store.delete(profile)
        return {"profile": profile.name, "message": "Profil dihapus."}
    if action == "proxy-add":
        updated = proxy.set_port(store, profile, options.port)
        return {**updated.public(), "proxy": proxy.url(updated)}
    if action == "up":
        connections.start(profile)
    elif action == "down":
        connections.stop(profile.name)
    elif action == "restart":
        connections.restart(profile)
    elif action == "proxy-start":
        proxy.start(profile)
    elif action == "proxy-stop":
        proxy.stop(profile.name)
    return health.measure(profile)


def _recovery_action(options: argparse.Namespace) -> dict[str, Any]:
    if options.command in {"confirm", "rollback"}:
        return recovery.finish(options.id, confirm=options.command == "confirm")
    if options.recovery_action == "emergency":
        return recovery.emergency()
    return recovery.start_test(dry_run=options.dry_run)


def _profile_action(action: str, options: argparse.Namespace) -> tuple[dict[str, Any], int]:
    data = b""
    if action in {"import", "replace"}:
        if options.file != "-":
            raise InputError("Impor harus membaca berkas dari akun pengguna.")
        data = sys.stdin.buffer.read(MAX_CONFIG_BYTES + 1)
    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    store = ProfileStore()
    with config.change_lock(shared=action in READ_ACTIONS):
        if action in CHANGE_ACTIONS:
            return _change(action, options, store, data), 0
        return _read_action(action, options, store)


def main() -> int:
    try:
        check_owner()
        arguments = sys.argv[1:]
        if "-h" in arguments or "--help" in arguments:
            raise InputError("Lihat bantuan melalui vpn --help.")
        options = parse_arguments(arguments)
        action = options.command
        if action == "proxy":
            action = f"proxy-{options.proxy_action}"
        if action == "main":
            result, code = main_preview.preview(options.profile, ProfileStore())
        elif action in RECOVERY_ACTIONS:
            result, code = _recovery_action(options), 0
        elif action in READ_ACTIONS | CHANGE_ACTIONS:
            result, code = _profile_action(action, options)
        else:
            raise InputError("Operasi admin tidak tersedia.")
    except VpnError as error:
        result, code = {"message": str(error)}, error.exit_code
    except OSError:
        result, code = {"message": "Operasi sistem gagal. Periksa izin dan vpn doctor."}, 1
    print(json.dumps({"schema_version": 1, **result}, ensure_ascii=False))
    return code
