import contextlib
import getpass
import io
import json
import os
import stat
import sys
import warnings
from pathlib import Path
from typing import Any

from vpn_manager import __version__, config
from vpn_manager.arguments import (
    DISPLAY_FLAGS,
    PROFILE_CHANGES,
    SESSION_KEYS,
    parse_arguments,
    parser,
)
from vpn_manager.errors import BusyError, InputError, PermissionError, VpnError
from vpn_manager.linux import desktop_apps, xfce_shortcuts
from vpn_manager.linux.commands import run
from vpn_manager.linux.direct_exec import existing_process
from vpn_manager.services.doctor import diagnose
from vpn_manager.services.private_keys import validate_name
from vpn_manager.wg_config import MAX_CONFIG_BYTES, parse_wireguard, validate_private_key

ADMIN_EXECUTABLE = "/usr/local/libexec/vpn-manager-admin"
ADMIN_TIMEOUT_SECONDS = 420


def emit(
    payload: dict[str, Any],
    json_output: bool,
    exit_code: int,
    *,
    action: str = "",
    verbose: bool = False,
    no_color: bool = False,
) -> int:
    if json_output:
        print(json.dumps({"schema_version": 1, **payload}, ensure_ascii=False))
    else:
        from vpn_manager.output import display

        display(action, payload, exit_code, verbose=verbose, no_color=no_color)
    return exit_code


def _read_import(filename: str) -> bytes:
    if os.geteuid() == 0:
        raise PermissionError("Jalankan perintah profil VPN dari akun pemilik tanpa sudo.")
    try:
        descriptor = os.open(filename, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise InputError("Pilih berkas konfigurasi WireGuard biasa.")
            data = stream.read(MAX_CONFIG_BYTES + 1)
    except OSError:
        raise InputError("Berkas WireGuard tidak bisa dibaca dari akun ini.") from None
    if not data or len(data) > MAX_CONFIG_BYTES:
        raise InputError("Ukuran berkas WireGuard tidak valid.")
    return data


def _call_admin(arguments: list[str], data: bytes | None) -> tuple[dict[str, Any], int]:
    if not Path(ADMIN_EXECUTABLE).is_file():
        raise VpnError("Komponen admin belum terpasang. Jalankan bash scripts/install.sh.")
    response = run(
        ["sudo", "-n", "--", ADMIN_EXECUTABLE, *arguments],
        check=False,
        timeout_seconds=ADMIN_TIMEOUT_SECONDS,
        data=data,
    )
    try:
        payload = json.loads(response.stdout)
        if not isinstance(payload, dict) or payload.pop("schema_version", None) != 1:
            raise ValueError
    except (UnicodeError, ValueError):
        if response.returncode:
            raise PermissionError(
                "Akses admin ditolak. Gunakan akun pemilik VPN Manager."
            ) from None
        raise VpnError("Komponen admin tidak mengembalikan hasil yang valid.") from None
    return payload, response.returncode


def _desktop_change(options: Any, arguments: list[str]) -> tuple[dict[str, Any], int]:
    action = options.exclude_action
    target = None
    if (
        action == "add"
        and options.kind == "app"
        and desktop_apps.DESKTOP_ID.fullmatch(options.target)
    ):
        target = options.target
    elif action in {"enable", "disable", "remove"}:
        report, code = _call_admin(["exclude", "list"], None)
        if code:
            return report, code
        for rule in report["exclusions"]:
            if (
                options.id.isascii()
                and options.id.isdecimal()
                and len(options.id) <= 18
                and rule["id"] == int(options.id)
                and rule["type"] == "app"
                and desktop_apps.DESKTOP_ID.fullmatch(rule["target"])
            ):
                target = rule["target"]
                break
    if target is None:
        return _call_admin(arguments, None)
    directory = desktop_apps.app_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise VpnError("Cannot create the user applications directory.") from None
    with config.change_lock(directory / ".vpn-manager.lock"):
        app = desktop_apps.select(target) if action in {"add", "enable"} else None
        data = json.dumps(str(directory.resolve())).encode() if app else None
        report, code = _call_admin(arguments, data)
        if code:
            return report, code
        try:
            if app:
                desktop_apps.publish(app)
            else:
                desktop_apps.withdraw(target)
            xfce_shortcuts.refresh(None if app else target)
        except (OSError, UnicodeError, VpnError):
            hint = "Run vpn exclude enable again." if app else "Check the user launcher."
            raise VpnError(f"Rule saved. Desktop launcher update failed. {hint}") from None
        return report, code


def _prompt_key(name: str, *, json_output: bool) -> bytes:
    validate_name(name)
    if json_output or not sys.stdin.isatty():
        raise InputError("Adding a private key requires an interactive terminal without --json.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            value = getpass.getpass("WireGuard private key (hidden): ")
    except (KeyboardInterrupt, EOFError):
        raise InputError("Operation cancelled.") from None
    except (getpass.GetPassWarning, OSError):
        raise InputError("Cannot read private key with terminal echo disabled.") from None
    if not value:
        raise InputError("Operation cancelled.")
    return (validate_private_key(value.strip()) + "\n").encode("ascii")


def _choose_key(keys: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    try:
        for index, key in enumerate(keys, 1):
            profiles = ", ".join(key["profiles"]) or "unused"
            print(f"{index}. {key['name']} ({profiles})", file=sys.stderr)
        print(
            "Choose a saved key number, 'n' for a new key, or Enter to cancel: ",
            end="",
            file=sys.stderr,
            flush=True,
        )
        choice = input().strip()
        if choice == "n":
            print("New key name (Enter to cancel): ", end="", file=sys.stderr, flush=True)
            if name := input().strip():
                return None, validate_name(name)
        elif not choice:
            raise InputError("Operation cancelled.")
        else:
            for index, key in enumerate(keys, 1):
                if choice == str(index):
                    return key["name"], None
            raise InputError("Invalid private key selection.")
    except (KeyboardInterrupt, EOFError):
        pass
    raise InputError("Operation cancelled.")


def _import_profile(options: Any) -> tuple[dict[str, Any], int]:
    data = _read_import(options.file)
    settings = parse_wireguard(data, allow_missing_key=True)
    saved, new = options.key, options.new_key
    if settings.private_key and (saved is not None or new is not None):
        raise InputError("Choose only one source for the WireGuard private key.")
    if not settings.private_key and saved is None and new is None:
        if options.json or not sys.stdin.isatty():
            raise InputError("Select a saved private key with --key NAME.")
        report, code = _call_admin(["keys", "list"], None)
        if code:
            return report, code
        saved, new = _choose_key(report["keys"])
    arguments = ["import", "-", options.profile, f"--label={options.label}"]
    if options.port is not None:
        arguments.append(f"--port={options.port}")
    if saved is not None:
        arguments.append(f"--key={validate_name(saved)}")
    if new is not None:
        data = _prompt_key(new, json_output=options.json) + data
        arguments.append(f"--new-key={new}")
    return _call_admin(arguments, data)


def _change_profile(options: Any) -> tuple[dict[str, Any], int]:
    arguments = [options.command, options.profile]
    if getattr(options, "menu_role", None) in {"profile", "main"}:
        arguments[:0] = ["menu-data", options.menu_role]
    data = None
    if options.command == "change-location":
        data = _read_import(options.file)
        arguments.append("-")
        if options.key is not None:
            arguments.append(f"--key={validate_name(options.key)}")
        if options.key_source is not None:
            arguments.append("--keep-key" if options.key_source == "current" else "--use-file-key")
        if options.label is not None:
            arguments.append(f"--label={options.label}")
    else:
        arguments.append(validate_name(options.key))
    if options.dry_run:
        return _call_admin([*arguments, "--dry-run"], data)
    confirmation = options.confirm
    if confirmation is None:
        report, code = _call_admin([*arguments, "--dry-run"], data)
        if code:
            return report, code
        if report["reconnect"]:
            if options.json or not sys.stdin.isatty():
                raise InputError(
                    "Run --dry-run --json and pass its confirmation token with --apply --confirm TOKEN."
                )
            emit(report, False, 0, action=options.command, no_color=options.no_color)
            try:
                approved = input("Apply and reconnect? [y/N] ").strip().lower()
            except (KeyboardInterrupt, EOFError):
                approved = ""
            if approved not in {"y", "yes"}:
                raise InputError("Operation cancelled.")
        confirmation = report["confirmation"]
    return _call_admin([*arguments, "--apply", f"--confirm={confirmation}"], data)


def _route(options: Any, arguments: list[str]) -> tuple[dict[str, Any], int]:
    if options.command == "doctor":
        report = diagnose()
        return report, int(bool(report["missing_packages"]))
    if options.command is None:
        return {"help": parser().format_help()}, 0
    arguments = [arg for arg in arguments if arg not in DISPLAY_FLAGS]
    data = None
    if options.command == "exclude":
        action = options.exclude_action
        if action == "apps":
            return {"applications": desktop_apps.list_apps()}, 0
        if action == "open":
            command = options.app_command
            if not command:
                raise InputError("Open this app from its XFCE menu entry.")
            app = desktop_apps.select(options.target)
            command = app.validate_command(command)
            if existing_process(command[0]):
                raise BusyError("Close the running application before opening it via Direct.")
            data = json.dumps(
                {
                    "command": command,
                    "session": {key: os.environ[key] for key in SESSION_KEYS if key in os.environ},
                    "environment": {
                        key: os.environ[key] for key in desktop_apps.APP_ENV if key in os.environ
                    },
                }
            ).encode()
            return _call_admin(["exclude", "open", options.target], data)
        if action in {"add", "enable", "disable", "remove"}:
            args = [arg for arg in arguments if arg != "--json"]
            if getattr(options, "menu_role", None) == "exclude":
                args[:0] = ["menu-data", "exclude"]
            return _desktop_change(options, args)
    if options.command == "import":
        return _import_profile(options)
    if options.command in PROFILE_CHANGES:
        return _change_profile(options)
    if options.command == "keys" and options.key_action == "add":
        data = _prompt_key(options.name, json_output=options.json)
    elif options.command == "replace":
        data = _read_import(options.file)
        arguments = ["replace", options.profile, "-"]
    elif options.command == "run" or (
        options.command == "exclude" and options.exclude_action == "launch"
    ):
        data = json.dumps(
            {key: os.environ[key] for key in SESSION_KEYS if key in os.environ}
        ).encode()
    if options.command not in {"logs", "list"}:
        arguments = [arg for arg in arguments if arg != "--json"]
    if getattr(options, "menu_role", None) == "report":
        arguments = ["menu-data", "report", *arguments]
    return _call_admin(arguments, data)


def main(arguments: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    app_command = []
    if arguments[:2] == ["exclude", "open"] and "--" in arguments:
        separator = arguments.index("--")
        arguments, app_command = arguments[:separator], arguments[separator + 1 :]
    json_output = "--json" in arguments
    try:
        if json_output:
            capture = io.StringIO()
            try:
                with contextlib.redirect_stdout(capture):
                    options = parse_arguments(arguments)
            except SystemExit as stop:
                return emit({"help": capture.getvalue()}, True, stop.code)
        else:
            options = parse_arguments(arguments)
            if options.command is None and not options.version:
                parser().print_help()
                return 0
        if options.version:
            if options.command is not None:
                raise InputError("Use vpn --version without a command.")
            if json_output:
                return emit({"version": __version__}, True, 0)
            print(f"VPN Manager v{__version__}")
            return 0
        options.app_command = app_command
        if options.command == "menu":
            if json_output:
                raise InputError("Run vpn menu in a terminal without --json.")
            from vpn_manager.menu import run_menu

            return run_menu(_route, _call_admin, _read_import, no_color=options.no_color)
        payload, code = _route(options, arguments)
        action = options.command
        if action == "proxy":
            action = f"proxy-{options.proxy_action}"
        return emit(
            payload,
            json_output,
            code,
            action=action,
            verbose=options.verbose,
            no_color=options.no_color,
        )
    except VpnError as error:
        return emit(
            {"message": str(error)},
            json_output,
            error.exit_code,
            no_color="--no-color" in arguments,
        )


if __name__ == "__main__":
    raise SystemExit(main())
