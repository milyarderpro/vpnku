import argparse
import json
import os
import sys
from typing import Any

from vpn_manager import config
from vpn_manager.arguments import (
    APP_REQUEST_LIMIT, PROFILE_CHANGES, SESSION_KEYS, SESSION_LIMIT, parse_arguments,
)
from vpn_manager.errors import BusyError, InputError, PermissionError, VpnError
from vpn_manager.linux import systemd
from vpn_manager.services import (
    automatic,
    connections,
    exclusions,
    health,
    main_preview,
    main_vpn,
    profile_changes,
    proxy,
    public_admin,
    recovery,
)
from vpn_manager.services.profiles import Profile, ProfileStore
from vpn_manager.wg_config import MAX_CONFIG_BYTES, validate_private_key

READ_ACTIONS = {"list", "info", "status", "logs", "ip", "check", "ready", "proxy-list"}
CHANGE_ACTIONS = {
    "import", "label", "replace", "delete", "up", "down", "restart",
    "proxy-add", "proxy-start", "proxy-stop", "autostart",
} | PROFILE_CHANGES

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
        main = main_vpn.status()
        profiles = [profile for profile in store.list() if not main or profile.name != main["profile"]]
        reports = health.measure_all(profiles)
        requested = action == "status" and options.host_ip
        # The profile scan can outlive the rollback deadline. Only serialize
        # the final state check and optional unbound host probe with recovery.
        with recovery.observation():
            latest = main_vpn.status(check_ip=False)
            fields = ("profile", "protection", "link_up")
            if any((main or {}).get(key) != (latest or {}).get(key) for key in fields):
                raise BusyError("VPN state changed. Retry the status check.")
            safe = not latest or (latest["protection"] == "active" and latest["link_up"])
            host = health.inspect_host(check_ip=requested and safe)
        if main:
            reports.append(_main_health(store.get(main["profile"]), main))
            reports.sort(key=lambda item: item["profile"])
        health.annotate_duplicates(reports, unique=action == "check")
        check = host["host_ip_check"]
        result = {**host, "profiles": reports}
        if main:
            result.update(main_vpn=main, host_network="main_vpn",
                          host_network_status=main["protection"])
            if requested:
                if (not check["public_ip"] or not main["public_ip"]
                        or main["connection"] != "verified"):
                    check["state"] = "failed"
                elif check["public_ip"] != main["public_ip"]:
                    check["state"] = "mismatch"
        if action == "check":
            summary, failed = health.summarize_duplicate_check(reports)
            result["duplicate_check"] = summary
            return result, int(failed)
        return result, int(requested and check["state"] != "verified")
    profile = store.get(options.profile)
    if action == "logs":
        units = (connections.network_unit(profile.name), *proxy.proxy_units(profile.name),
                 f"vpn-manager-auto@{profile.name}.service")
        if not options.json:
            return {**profile.public(), "entries": systemd.timeline(units)}, 0
        return {**profile.public(),
                "events": [event for unit in units for event in systemd.read_journal(unit)]}, 0
    main = main_vpn.status(check_ip=False)
    if action == "ready" and options.unique:
        result, _ = _read_action("check", options, store)
        report = next(item for item in result["profiles"] if item["profile"] == profile.name)
    elif main and main["profile"] == profile.name:
        report = _main_health(profile, main_vpn.status() or main)
    else:
        report = health.measure(profile)
    needs_ready = action in {"ip", "ready"}
    return report, int(needs_ready and not report["ready"])


def _main_health(profile: Profile, status: dict[str, Any]) -> dict[str, Any]:
    verified = status["protection"] == "active" and status["connection"] == "verified"
    state = "healthy" if verified else ("unknown" if status["link_up"] else "blocked")
    return {
        **profile.public(), "state": state, "public_ip": status["public_ip"], "ready": verified,
        "desired_up": status["link_up"], "tunnel_link": "up" if status["link_up"] else "down",
        "tunnel_unit": None, "proxy_unit": None, "proxy_dns_check": "unknown",
        "route_protected": status["protection"] == "active", "dns_check": status["dns_check"],
        "proxy": None, "proxy_listening": False, "proxy_public_ip": None,
        "tunnel_public_ip": status["public_ip"], "last_handshake": None,
        "is_connected": verified, "checked_at": status["checked_at"],
        "verified_at": status["checked_at"] if verified else None, "uniqueness": "unchecked",
        "duplicates": [], "reasons": [] if verified else ["main_vpn_" + state],
    }


def _verify_replacement(profile: Profile, has_proxy: bool) -> bool:
    return health.measure(profile, require_proxy=has_proxy)["ready"]


def _change(
    action: str, options: argparse.Namespace, store: ProfileStore, data: bytes, new_key: str = "",
) -> dict[str, Any]:
    if action == "import":
        return store.add(
            options.profile, data, options.label, options.port,
            stored_key=options.key, new_key_name=options.new_key, new_key=new_key,
        ).public()
    profile = store.get(options.profile)
    main = main_vpn.current()
    is_main = bool(main and profile.name == main.profile)
    if action == "autostart":
        if options.setting == "status":
            return automatic.configure(profile, "status", "")
        with recovery.main_operation():
            if options.setting == "on" and profile.replacement_pending:
                raise BusyError("Finish profile recovery before enabling autostart.")
            return automatic.configure(profile, options.setting, "main" if is_main else "profile")
    if is_main:
        if action in {"up", "down", "restart"}:
            return main_vpn.profile_action(action, profile)
        if action != "label":
            raise InputError("Release main VPN protection before changing this profile.")
    if profile.replacement_pending:
        if action == "down":
            automatic.pause(profile.name)
            connections.recover_replacement(store, profile.name)
            return health.measure(store.get(profile.name))
        raise VpnError("Ada pemulihan profil tertunda. Jalankan vpn down untuk profil ini.")
    if action == "label":
        return store.relabel(profile.name, options.label).public()
    if action == "replace":
        return connections.replace_config(store, profile, data, _verify_replacement).public()
    if action in PROFILE_CHANGES:
        location = action == "change-location"
        return profile_changes.change(
            store, profile, _verify_replacement, data=data if location else None,
            saved_key=options.key, key_source=options.key_source if location else None,
            label=options.label if location else None, dry_run=options.dry_run,
            confirmation=options.confirm,
        )
    if action == "delete":
        automatic.pause(profile.name)
        connections.stop(profile.name)
        automatic.configure(profile, "off", "")
        store.delete(profile)
        return {"profile": profile.name, "message": "Profil dihapus."}
    if action == "proxy-add":
        updated = proxy.set_port(store, profile, options.port)
        return {**updated.public(), "proxy": proxy.url(updated)}
    if action in {"up", "restart"}:
        connections.check_key_available(profile)
        automatic.begin(profile, "profile")
    if action == "up":
        connections.start(profile, retain_proxy_request=True)
    elif action == "down":
        automatic.pause(profile.name)
        connections.stop(profile.name)
    elif action == "restart":
        connections.restart(profile, retain_proxy_request=True)
    elif action == "proxy-start":
        proxy.start(profile)
    elif action == "proxy-stop":
        proxy.stop(profile.name)
    return health.measure(profile)


def _recovery_action(options: argparse.Namespace) -> dict[str, Any]:
    if options.command in {"confirm", "rollback"}:
        return recovery.finish(options.id, confirm=options.command == "confirm")
    if options.recovery_action == "release":
        return main_vpn.release()
    if options.recovery_action == "emergency":
        return recovery.emergency()
    return recovery.start_test(dry_run=options.dry_run)


def _profile_action(action: str, options: argparse.Namespace) -> tuple[dict[str, Any], int]:
    data = b""
    new_key = ""
    if action in {"import", "replace", "change-location"}:
        if options.file != "-":
            raise InputError("Impor harus membaca berkas dari akun pengguna.")
        if action == "import" and options.new_key is not None:
            new_key = _read_key()
        data = sys.stdin.buffer.read(MAX_CONFIG_BYTES + 1)
    preview = action in PROFILE_CHANGES and options.dry_run
    if not preview:
        config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    store = ProfileStore()
    with config.change_lock(config.LOCK_FILE, shared=preview or action in READ_ACTIONS, create=not preview):
        if action in CHANGE_ACTIONS:
            report = _change(action, options, store, data, new_key)
            main = report.get("main_vpn")
            return report, int(bool(main and action in {"up", "restart"}
                                    and main["connection"] != "verified"))
        return _read_action(action, options, store)


def _read_key() -> str:
    line = sys.stdin.buffer.readline(46)
    try:
        if len(line) != 45 or not line.endswith(b"\n"):
            raise ValueError
        return validate_private_key(line[:-1].decode("ascii"))
    except (UnicodeError, ValueError):
        raise InputError("Invalid WireGuard private key input.") from None


def _key_action(options: argparse.Namespace, store: ProfileStore) -> dict[str, Any]:
    action = options.key_action
    value = _read_key() if action == "add" else ""
    if action == "add" and sys.stdin.buffer.read(1):
        raise InputError("Invalid WireGuard private key input.")
    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    with config.change_lock(config.LOCK_FILE, shared=action in {"list", "info"}):
        references = store.key_references()
        if action == "list":
            return {"keys": [key.public(references.get(key.public_key, []))
                             for key in store.keys.list()]}
        if action == "add":
            key, created = store.keys.prepare(value, options.name)
            if created:
                store.keys.save(key)
            return {"key": key.public(references.get(key.public_key, [])), "created": created}
        if action == "rename":
            key = store.keys.rename(options.name, options.new_name)
        else:
            key = store.keys.by_name(options.name)
        names = references.get(key.public_key, [])
        if action == "delete":
            if names:
                raise InputError("Private key is referenced by: " + ", ".join(names) + ".")
            # Persist any previous unlink before dropping the key a backup would reference.
            config.sync_directory(store.directory)
            store.keys.delete(key)
            return {"key": key.public(names), "message": "Private key deleted."}
        result = {"key": key.public(names)}
        if action == "rename":
            result["message"] = "Private key renamed."
        return result


def _app_request() -> dict[str, Any]:
    from vpn_manager.linux import desktop_apps

    data = sys.stdin.buffer.read(APP_REQUEST_LIMIT + 1)
    try:
        request = json.loads(data)
        if (len(data) > APP_REQUEST_LIMIT or not isinstance(request, dict)
                or set(request) != {"command", "session", "environment"}):
            raise ValueError
        argv = request["command"]
        if (not isinstance(argv, list) or not argv or len(argv) > 256
                or any(not isinstance(arg, str) or "\0" in arg for arg in argv)):
            raise ValueError
        for name, allowed in (("session", SESSION_KEYS), ("environment", desktop_apps.APP_ENV)):
            values = request[name]
            if not isinstance(values, dict) or any(
                key not in allowed or not isinstance(value, str)
                or len(value) > SESSION_LIMIT or not value.isprintable()
                for key, value in values.items()
            ):
                raise ValueError
    except (ValueError, OSError):
        raise InputError("Invalid desktop launch request.") from None
    return request


def _session(options: argparse.Namespace) -> dict[str, Any]:
    if options.command == "exclude" and options.exclude_action == "open":
        return _app_request()
    if options.command == "exclude" and options.exclude_action in {"add", "enable"}:
        data = sys.stdin.buffer.read(SESSION_LIMIT + 1)
        if not data:
            return {}
        try:
            launcher_dir = json.loads(data)
            if len(data) > SESSION_LIMIT or not isinstance(launcher_dir, str):
                raise ValueError
        except (UnicodeError, ValueError):
            raise InputError("Invalid desktop applications directory.") from None
        return {"launcher_dir": launcher_dir}
    if options.command != "run" and options.exclude_action != "launch":
        return {}
    data = sys.stdin.buffer.read(SESSION_LIMIT + 1)
    try:
        environment = json.loads(data or b"{}")
        if len(data) > SESSION_LIMIT or not isinstance(environment, dict) or any(
            key not in SESSION_KEYS or not isinstance(value, str) or not value.isprintable()
            for key, value in environment.items()
        ):
            raise ValueError
    except (UnicodeError, ValueError):
        raise InputError("Invalid desktop session settings.") from None
    return environment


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
            if options.dry_run:
                result, code = main_preview.preview(options.profile, ProfileStore())
            else:
                result, code = main_vpn.apply(options.profile, ProfileStore()), 0
        elif action == "keys":
            result, code = _key_action(options, ProfileStore()), 0
        elif action in {"exclude", "run"}:
            result, code = exclusions.execute(options, ProfileStore(), _session(options)), 0
        elif action in {"public-admin", "public-access"}:
            result, code = public_admin.execute(options), 0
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
