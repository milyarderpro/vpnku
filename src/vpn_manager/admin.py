import argparse
import json
import os
import sys
from contextlib import suppress
from functools import partial
from typing import Any

from vpn_manager import config
from vpn_manager.arguments import (
    APP_REQUEST_LIMIT,
    PROFILE_CHANGES,
    SESSION_KEYS,
    SESSION_LIMIT,
    parse_arguments,
)
from vpn_manager.errors import BusyError, InputError, PermissionError, VpnError
from vpn_manager.linux import main_guard, systemd
from vpn_manager.linux.wireguard import format_endpoint
from vpn_manager.services import (
    automatic,
    connections,
    duplicate_ip,
    exclusions,
    health,
    main_preview,
    main_vpn,
    profile_changes,
    proxy,
    public_admin,
    recovery,
)
from vpn_manager.services.private_keys import validate_name
from vpn_manager.services.profiles import Profile, ProfileStore
from vpn_manager.wg_config import MAX_CONFIG_BYTES, validate_private_key, validate_public_key

READ_ACTIONS = {"list", "info", "status", "logs", "ip", "check", "ready", "proxy-list"}
CHANGE_ACTIONS = {
    "import",
    "label",
    "replace",
    "delete",
    "up",
    "down",
    "restart",
    "proxy-add",
    "proxy-start",
    "proxy-stop",
    "autostart",
    "schedule",
    "auto-resolve-duplicate-ip",
    "kill-switch",
} | PROFILE_CHANGES

RECOVERY_ACTIONS = {"confirm", "rollback", "recovery"}


def _menu_arguments(arguments: list[str]) -> argparse.Namespace:
    """The owner-only menu adapter adds context and keeps the public JSON unchanged."""
    if len(arguments) < 3:
        raise InputError("Invalid menu request.")
    role, *command = arguments[1:]
    expected_mode = None
    expected_main = None
    if role == "access":
        if len(command) < 3:
            raise InputError("Invalid Public Access request.")
        expected_mode, scope, *command = command
        if expected_mode not in config.PUBLIC_ACCESS_MODES or scope not in {"main", "default"}:
            raise InputError("Invalid Public Access preview context.")
        expected_main = scope == "main"
    expected_key = None
    if role in {"import-save", "key-manage"}:
        if len(command) < 2:
            raise InputError("Missing private key identity.")
        expected_key = validate_public_key(command.pop(0))
    expected_name = None
    if role == "import-save":
        if len(command) < 2:
            raise InputError("Missing private key name.")
        expected_name = validate_name(command.pop(0))
    inspect_profile = role == "profile" and len(command) == 2 and command[0] == "inspect"
    recover_profile = role == "profile" and len(command) == 2 and command[0] == "recover"
    if inspect_profile:
        command[0] = "info"
    if recover_profile:
        command[0] = "down"
    # The menu supplies a literal label, including values that resemble display flags.
    if role == "profile" and len(command) == 4 and command[0] == "label" and command[2] == "--":
        options = parse_arguments([*command[:2], ""])
        options.label = command[3]
    else:
        options = parse_arguments(command)
    shared = {"info", "logs", "up", "down", "restart", "autostart", "schedule"}
    if (
        role == "access"
        and options.command == "public-access"
        and options.public_access_action == "set"
    ):
        options.expected_mode = expected_mode
        options.expected_main = expected_main
    elif role in {"import-preview", "import-save"} and options.command == "import":
        options.expected_key = expected_key
        options.expected_name = expected_name
    elif role == "key-preview" and options.command == "keys" and options.key_action == "add":
        pass
    elif (
        role == "key-manage"
        and options.command == "keys"
        and options.key_action
        in {
            "info",
            "rename",
            "delete",
        }
    ):
        options.expected_key = expected_key
    # Keep menu authorization explicit for each role's command allowlist.
    elif (  # noqa: SIM114
        role == "exclude"
        and options.command == "exclude"
        and options.exclude_action
        in {
            "add",
            "enable",
            "disable",
            "remove",
        }
    ):
        pass
    elif role == "report" and (  # noqa: SIM114
        options.command in {"status", "check", "list"}
        or (options.command == "proxy" and options.proxy_action == "list")
    ):
        pass
    elif role in {"main", "profile"} and options.command in shared:  # noqa: SIM114
        pass
    elif role == "main" and options.command in PROFILE_CHANGES | {"kill-switch"}:  # noqa: SIM114
        pass
    elif role == "profile" and (
        options.command in {"auto-resolve-duplicate-ip", "delete", "label"} | PROFILE_CHANGES
        or (options.command == "proxy" and options.proxy_action in {"add", "start", "stop"})
    ):
        pass
    else:
        raise InputError("Invalid menu request.")
    options.menu_role = role
    options.menu_inspect_profile = inspect_profile
    options.menu_recover_profile = recover_profile
    return options


def _menu_target(profile: Profile, main: main_vpn.MainVPN | None, role: str) -> None:
    if (role == "main") != bool(main and main.profile == profile.name):
        raise BusyError("The main VPN assignment changed. Refresh the dashboard.")


def check_owner() -> None:
    """Accept an installed owner's sudo request or a direct root invocation."""
    if os.geteuid() != 0:
        raise PermissionError("Operasi ini memerlukan akses admin VPN Manager.")
    caller = os.environ.get("SUDO_UID")
    if caller is not None and caller != str(config.owner_uid()):
        raise PermissionError("Hanya pemilik VPN Manager yang boleh menjalankan operasi ini.")


def _add_health_config_ids(profiles: list[Profile], reports: list[dict[str, Any]]) -> None:
    # Without the installation key, the menu cannot reuse these observations.
    with suppress(VpnError):
        key = config.profile_confirmation_key()
        for profile, report in zip(profiles, reports, strict=True):
            report["health_config_id"] = profile_changes.health_config_id(profile, key)


def _read_action(
    action: str, options: argparse.Namespace, store: ProfileStore
) -> tuple[dict[str, Any], int]:
    if action == "list":
        profiles = [profile.public() for profile in store.list()]
        if not options.json:
            main = main_vpn.current()
            for item in profiles:
                if main and item["profile"] == main.profile:
                    link = main_guard.index(main.token)
                    item["tunnel_unit"] = "active" if link is not None else "inactive"
                else:
                    item["tunnel_unit"] = systemd.service_state(
                        connections.network_unit(item["profile"])
                    )
        return {"profiles": profiles}, 0
    if action == "proxy-list":
        profiles = [
            {
                **profile.public(),
                "proxy": proxy.url(profile),
                "proxy_unit": systemd.service_state(proxy.proxy_units(profile.name)[0]),
            }
            for profile in store.list()
            if profile.port is not None
        ]
        return {"profiles": profiles}, 0
    if action in {"status", "check"}:
        main = main_vpn.status()
        profiles = [
            profile for profile in store.list() if not main or profile.name != main["profile"]
        ]
        reports = health.measure_all(profiles)
        if getattr(options, "menu_role", None) == "report" and action == "status":
            _add_health_config_ids(profiles, reports)
        requested = action == "status" and options.host_ip
        # The profile scan can outlive the rollback deadline. Only serialize
        # the final state check and optional unbound host probe with recovery.
        with recovery.observation():
            latest = main_vpn.status(check_ip=False)
            fields = ("profile", "protection", "link_up")
            if any((main or {}).get(key) != (latest or {}).get(key) for key in fields):
                raise BusyError("VPN state changed. Retry the status check.")
            default = bool(latest and latest["protection"] == "default")
            safe = not latest or default or (latest["protection"] == "active" and latest["link_up"])
            host = health.inspect_host(check_ip=requested and safe)
        if main:
            reports.append(_main_health(store.get(main["profile"]), main))
            reports.sort(key=lambda item: item["profile"])
        health.annotate_duplicates(reports, unique=action == "check")
        check = host["host_ip_check"]
        result = {**host, "profiles": reports}
        if main:
            result.update(
                main_vpn=main,
                host_network="jaringan bawaan" if default else "main_vpn",
                host_network_status=main["protection"],
            )
            if requested and not default:
                if (
                    not check["public_ip"]
                    or not main["public_ip"]
                    or main["connection"] != "verified"
                ):
                    check["state"] = "failed"
                elif check["public_ip"] != main["public_ip"]:
                    check["state"] = "mismatch"
        if action == "check":
            summary, failed = health.summarize_duplicate_check(reports)
            result["duplicate_check"] = summary
            return result, int(failed)
        return result, int(requested and check["state"] != "verified")
    profile = store.get(options.profile)
    menu_role = getattr(options, "menu_role", None)
    if menu_role:
        _menu_target(profile, main_vpn.current(), menu_role)
        if action == "info":
            settings = profile.wireguard
            result = {
                **profile.public(),
                **automatic.configure(profile, "status", ""),
                "endpoint": format_endpoint(settings.endpoint_host, settings.endpoint_port),
                "key_name": store.keys.get(profile.key_id).name if profile.key_id else None,
            }
            if menu_role == "profile":
                _add_health_config_ids([profile], [result])
                result["auto_resolve_duplicate_ip"] = automatic.duplicate_status(profile.name)[
                    "auto_resolve_duplicate_ip"
                ]
            if getattr(options, "menu_inspect_profile", False) and "health_config_id" in result:
                result["health"] = {
                    **health.measure(profile),
                    "health_config_id": result["health_config_id"],
                }
            return result, 0
    if action == "logs":
        automatic_unit = f"vpn-manager-auto@{profile.name}.service"
        if menu_role == "main":
            return {
                **profile.public(),
                "entries": systemd.timeline(
                    (
                        systemd.RECOVERY_BOOT_UNIT,
                        "vpn-manager-recovery-lan.service",
                        automatic_unit,
                    ),
                    sources=("Boot", "LAN", "Automatic"),
                ),
            }, 0
        units = (
            connections.network_unit(profile.name),
            *proxy.proxy_units(profile.name),
            automatic_unit,
        )
        if not options.json:
            return {**profile.public(), "entries": systemd.timeline(units)}, 0
        return {
            **profile.public(),
            "events": [event for unit in units for event in systemd.read_journal(unit)],
        }, 0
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
    state = health.main_state(status)
    verified = state == "healthy"
    return {
        **profile.public(),
        "state": state,
        "public_ip": status["public_ip"],
        "ready": verified,
        "desired_up": status.get("desired_up", status["link_up"]),
        "tunnel_link": "up" if status["link_up"] else "down",
        "tunnel_unit": None,
        "proxy_unit": None,
        "proxy_dns_check": "unknown",
        "route_protected": status["protection"] == "active",
        "dns_check": status["dns_check"],
        "proxy": None,
        "proxy_listening": False,
        "proxy_public_ip": None,
        "tunnel_public_ip": status["public_ip"],
        "last_handshake": None,
        "is_connected": verified,
        "checked_at": status["checked_at"],
        "verified_at": status["checked_at"] if verified else None,
        "uniqueness": "unchecked",
        "duplicates": [],
        "reasons": [] if state in ("healthy", "inactive") else ["main_vpn_" + state],
    }


def _verify_replacement(profile: Profile, has_proxy: bool) -> bool:
    return health.measure(profile, require_proxy=has_proxy, probe_relay=True)["ready"]


def _measure_profile_change(profile: Profile, role: str | None) -> dict[str, Any]:
    report = health.measure(profile)
    if role == "profile":
        _add_health_config_ids([profile], [report])
    return report


def _change(
    action: str,
    options: argparse.Namespace,
    store: ProfileStore,
    data: bytes,
    new_key: str = "",
) -> dict[str, Any]:
    if action == "import":
        kwargs = {"stored_key": options.key, "new_key_name": options.new_key, "new_key": new_key}
        args = (options.profile, data, options.label, options.port)
        role = getattr(options, "menu_role", None)
        if role is None:
            return store.add(*args, **kwargs).public()
        profile, key, created = store.prepare_import(*args, **kwargs)
        if role == "import-preview":
            settings = profile.wireguard
            return {
                **profile.public(),
                "key_name": key.name,
                "client_public_key": key.public_key,
                "endpoint": format_endpoint(settings.endpoint_host, settings.endpoint_port),
            }
        if (key.public_key, key.name) != (options.expected_key, options.expected_name):
            raise BusyError("The private key selection changed. Preview the import again.")
        return store.save_import(profile, key, created).public()
    profile = store.get(options.profile)
    main = main_vpn.current()
    is_main = bool(main and profile.name == main.profile)
    if role := getattr(options, "menu_role", None):
        _menu_target(profile, main, role)
        if (
            role == "profile"
            and action == "down"
            and options.menu_recover_profile != profile.replacement_pending
        ):
            raise BusyError("The profile recovery state changed. Check the current profile.")
        if action == "delete":
            connections.require_offline(profile.name)
        if action == "proxy-add" and profile.port is not None:
            raise BusyError("This profile already has a SOCKS5 port. Refresh the dashboard.")
    if action == "autostart":
        if options.setting == "status":
            return automatic.configure(profile, "status", "")
        with recovery.main_operation():
            if options.setting == "on" and profile.replacement_pending:
                raise BusyError("Finish profile recovery before enabling autostart.")
            return automatic.configure(profile, options.setting, "main" if is_main else "profile")
    if action == "schedule":
        if options.setting == "status":
            report = automatic.schedule_status(profile.name)
            if not is_main:
                report["auto_resolve_duplicate_ip"] = automatic.duplicate_status(profile.name)[
                    "auto_resolve_duplicate_ip"
                ]
            return report
        with recovery.main_operation():
            return automatic.configure_schedule(profile.name, options.setting)
    if action == "auto-resolve-duplicate-ip":
        if is_main:
            raise InputError("Auto Resolve Duplicate IP is available for additional profiles.")
        if options.setting == "status":
            return automatic.duplicate_status(profile.name)
        if options.setting == "on" and profile.replacement_pending:
            raise BusyError("Finish profile recovery before enabling Auto Resolve Duplicate IP.")
        with recovery.main_operation():
            return automatic.configure_duplicate_ip(profile, options.setting == "on", store)
    if is_main:
        if action in {"up", "down", "restart"}:
            report = main_vpn.profile_action(action, profile)
            with recovery.main_operation():
                automatic.check_duplicates(profile.name, store)
            return report
        if action == "kill-switch":
            return main_vpn.profile_action(action, profile, options.setting)
        if action not in PROFILE_CHANGES | {"label"}:
            raise InputError("Release main VPN protection before changing this profile.")
    elif action == "kill-switch":
        raise InputError("Kill Switch settings apply to the main VPN.")
    if profile.replacement_pending:
        if action == "down":
            automatic.pause(profile.name)
            connections.recover_replacement(store, profile.name)
            return _measure_profile_change(store.get(profile.name), role)
        raise VpnError("Ada pemulihan profil tertunda. Jalankan vpn down untuk profil ini.")
    if action == "label":
        return store.relabel(profile.name, options.label).public()
    if action == "replace":
        previous_start = duplicate_ip.started_at(profile.name)
        with recovery.main_operation():
            try:
                updated = connections.replace_config(store, profile, data, _verify_replacement)
            finally:
                if connections.requested(profile.name):
                    automatic.record_connection(
                        profile.name,
                        independent=duplicate_ip.started_at(profile.name) != previous_start,
                    )
                    automatic.check_duplicates(profile.name, store)
        return updated.public()
    if action in PROFILE_CHANGES:
        location = action == "change-location"
        operation = recovery.preview_guard() if options.dry_run else recovery.main_operation()
        with operation as pending:
            if pending:
                raise BusyError("Recovery pending. Confirm or roll back the transaction first.")
            previous_start = duplicate_ip.started_at(profile.name) if not options.dry_run else None
            report = profile_changes.change(
                store,
                profile,
                _verify_replacement,
                data=data if location else None,
                saved_key=options.key,
                key_source=options.key_source if location else None,
                label=options.label if location else None,
                dry_run=options.dry_run,
                confirmation=options.confirm,
                main=main_vpn.require(main.token) if is_main else None,
            )
            if not options.dry_run and report["reconnect"]:
                if not is_main:
                    automatic.record_connection(
                        profile.name,
                        independent=duplicate_ip.started_at(profile.name) != previous_start,
                    )
                automatic.check_duplicates(profile.name, store)
            return report
    if action == "delete":
        automatic.pause(profile.name)
        connections.stop(profile.name)
        automatic.configure(profile, "off", "")
        automatic.configure_schedule(profile.name, "off")
        store.delete(profile)
        duplicate_ip.remove_setting(profile.name)
        return {"profile": profile.name, "message": "Profil dihapus."}
    if action == "proxy-add":
        with recovery.main_operation():
            updated = proxy.set_port(store, profile, options.port)
            if proxy.requested(updated.name):
                automatic.check_duplicates(updated.name, store)
        return {**updated.public(), "proxy": proxy.url(updated)}
    name = profile.name
    if action == "down":
        automatic.pause(name)
        connections.stop(name)
    elif action == "proxy-stop":
        proxy.stop(name)
    else:
        with recovery.main_operation():
            _connect_profile(action, profile, store)
    report = _measure_profile_change(profile, role)
    if action in {"up", "restart"} and report.get("dns_check") == "passed":
        automatic.record_connection(name)
    return report


def _connect_profile(action: str, profile: Profile, store: ProfileStore) -> None:
    name = profile.name
    start_proxy_service = partial(automatic.start_proxy, store=store)
    if action in {"up", "restart"}:
        previous_start = duplicate_ip.started_at(name)
        connections.check_key_available(profile)
        automatic.begin(profile, "profile")
        if action == "up":
            start_proxy = proxy.requested(name) or not connections.requested(name)
            connections.start(
                profile,
                start_proxy=start_proxy,
                retain_proxy_request=True,
                start_proxy_service=start_proxy_service,
            )
        else:
            connections.restart(
                profile, retain_proxy_request=True, start_proxy_service=start_proxy_service
            )
        if duplicate_ip.started_at(name) != previous_start:
            duplicate_ip.clear(name)
    elif action == "proxy-start":
        start_proxy_service(profile)
    automatic.check_duplicates(name, store)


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
    preview = (action in PROFILE_CHANGES and options.dry_run) or getattr(
        options, "menu_role", None
    ) == "import-preview"
    read_only_setting = action == "auto-resolve-duplicate-ip" and options.setting == "status"
    if not (preview or read_only_setting):
        config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    store = ProfileStore()
    role = getattr(options, "menu_role", None)
    wait = (
        (role == "report" and action in READ_ACTIONS)
        or (role in {"profile", "main"} and action in {"info", "logs"})
        or (role == "profile" and action == "up")
    )
    wait_seconds = 3 if wait else 0
    if role is None and action in {"up", "restart", "proxy-start"}:
        wait_seconds = 30
    with config.change_lock(
        config.LOCK_FILE,
        shared=preview
        or action in READ_ACTIONS
        or (action == "schedule" and options.setting == "status")
        or read_only_setting,
        create=not (preview or read_only_setting),
        wait_seconds=wait_seconds,
    ):
        if action in CHANGE_ACTIONS:
            report = _change(action, options, store, data, new_key)
            main = report.get("main_vpn")
            return report, int(
                bool(main and action in {"up", "restart"} and main["connection"] != "verified")
            )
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
    preview = getattr(options, "menu_role", None) == "key-preview"
    expected_key = getattr(options, "expected_key", None)
    if not preview:
        config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    with config.change_lock(
        config.LOCK_FILE, shared=preview or action in {"list", "info"}, create=not preview
    ):
        references = store.key_references()
        if action == "list":
            return {
                "keys": [
                    key.public(references.get(key.public_key, [])) for key in store.keys.list()
                ]
            }
        if action == "add":
            key, created = store.keys.prepare(value, options.name)
            if created and not preview:
                store.keys.save(key)
            return {"key": key.public(references.get(key.public_key, [])), "created": created}
        key = store.keys.by_name(options.name)
        if expected_key is not None and key.public_key != expected_key:
            raise BusyError("The private key selection changed. Open the key list again.")
        if action == "rename":
            key = store.keys.rename(options.name, options.new_name)
        names = references.get(key.public_key, [])
        if action == "delete":
            if names:
                raise InputError("Private key is referenced by: " + ", ".join(names) + ".")
            # Persist any previous unlink before dropping the key a backup would reference.
            with recovery.main_operation():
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
        if (
            len(data) > APP_REQUEST_LIMIT
            or not isinstance(request, dict)
            or set(request) != {"command", "session", "environment"}
        ):
            raise ValueError
        argv = request["command"]
        if (
            not isinstance(argv, list)
            or not argv
            or len(argv) > 256
            or any(not isinstance(arg, str) or "\0" in arg for arg in argv)
        ):
            raise ValueError
        for name, allowed in (("session", SESSION_KEYS), ("environment", desktop_apps.APP_ENV)):
            values = request[name]
            if not isinstance(values, dict) or any(
                key not in allowed
                or not isinstance(value, str)
                or len(value) > SESSION_LIMIT
                or not value.isprintable()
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
        if (
            len(data) > SESSION_LIMIT
            or not isinstance(environment, dict)
            or any(
                key not in SESSION_KEYS or not isinstance(value, str) or not value.isprintable()
                for key, value in environment.items()
            )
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
        options = (
            _menu_arguments(arguments)
            if arguments[:1] == ["menu-data"]
            else parse_arguments(arguments)
        )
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
            result = public_admin.execute(
                options,
                expected_mode=getattr(options, "expected_mode", None),
                expected_main=getattr(options, "expected_main", None),
            )
            code = 0
        elif action in RECOVERY_ACTIONS:
            result, code = _recovery_action(options), 0
        elif action in READ_ACTIONS | CHANGE_ACTIONS:
            result, code = _profile_action(action, options)
        else:
            raise InputError("Operasi admin tidak tersedia.")
    except VpnError as error:
        result, code = {"message": str(error)}, error.exit_code
        if isinstance(error, profile_changes.KeyChoiceRequired) and arguments[:1] == ["menu-data"]:
            result["requires_key_choice"] = True
    except OSError:
        result, code = {"message": "Operasi sistem gagal. Periksa izin dan vpn doctor."}, 1
    print(json.dumps({"schema_version": 1, **result}, ensure_ascii=False))
    return code
