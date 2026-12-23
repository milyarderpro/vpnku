import contextlib
import io
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

from vpn_manager import config
from vpn_manager.arguments import DISPLAY_FLAGS, SESSION_KEYS, parse_arguments, parser
from vpn_manager.errors import BusyError, InputError, PermissionError, VpnError
from vpn_manager.linux import desktop_apps
from vpn_manager.linux.commands import run
from vpn_manager.linux.direct_exec import existing_process
from vpn_manager.services.doctor import diagnose
from vpn_manager.wg_config import MAX_CONFIG_BYTES

ADMIN_EXECUTABLE = "/usr/local/libexec/vpn-manager-admin"
ADMIN_TIMEOUT_SECONDS = 420


def emit(payload: dict[str, Any], json_output: bool, exit_code: int, *,
         action: str = "", verbose: bool = False, no_color: bool = False) -> int:
    if json_output:
        print(json.dumps({"schema_version": 1, **payload}, ensure_ascii=False))
    else:
        from vpn_manager.output import display
        display(action, payload, exit_code, verbose=verbose, no_color=no_color)
    return exit_code


def _read_import(filename: str) -> bytes:
    if os.geteuid() == 0:
        raise PermissionError("Jalankan vpn import atau vpn replace tanpa sudo.")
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
        check=False, timeout_seconds=ADMIN_TIMEOUT_SECONDS, data=data,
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
    if action == "add" and options.kind == "app" and desktop_apps.DESKTOP_ID.fullmatch(options.target):
        target = options.target
    elif action in {"enable", "disable", "remove"}:
        report, code = _call_admin(["exclude", "list"], None)
        if code:
            return report, code
        for rule in report["exclusions"]:
            if (options.id.isascii() and options.id.isdecimal() and len(options.id) <= 18
                    and rule["id"] == int(options.id) and rule["type"] == "app"
                    and desktop_apps.DESKTOP_ID.fullmatch(rule["target"])):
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
        report, code = _call_admin(arguments, None)
        if code:
            return report, code
        try:
            if app:
                desktop_apps.publish(app)
            else:
                desktop_apps.withdraw(target)
        except (OSError, UnicodeError, VpnError):
            hint = "Run vpn exclude enable again." if app else "Check the user launcher."
            raise VpnError(f"Rule saved. Desktop launcher update failed. {hint}") from None
        return report, code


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
            expected = desktop_apps.executable(app.command_program())
            if desktop_apps.executable(command[0]) != expected:
                raise InputError("Desktop launcher changed. Disable and re-enable its Direct rule.")
            if existing_process(expected):
                raise BusyError("Close the running application before opening it via Direct.")
            data = json.dumps({
                "command": [expected, *command[1:]],
                "session": {key: os.environ[key] for key in SESSION_KEYS if key in os.environ},
                "environment": {
                    key: os.environ[key] for key in desktop_apps.APP_ENV if key in os.environ
                },
            }).encode()
            return _call_admin(["exclude", "open", options.target], data)
        if action in {"add", "enable", "disable", "remove"}:
            args = [arg for arg in arguments if arg != "--json"]
            return _desktop_change(options, args)
    if options.command == "import":
        data = _read_import(options.file)
        arguments = ["import", "-", options.profile, f"--label={options.label}"]
        if options.port is not None:
            arguments.append(f"--port={options.port}")
    elif options.command == "replace":
        data = _read_import(options.file)
        arguments = ["replace", options.profile, "-"]
    elif options.command == "run" or (
        options.command == "exclude" and options.exclude_action == "launch"
    ):
        data = json.dumps({key: os.environ[key] for key in SESSION_KEYS if key in os.environ}).encode()
    if options.command not in {"logs", "list"}:
        arguments = [arg for arg in arguments if arg != "--json"]
    return _call_admin(arguments, data)


def main(arguments: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    app_command = []
    if arguments[:2] == ["exclude", "open"] and "--" in arguments:
        separator = arguments.index("--")
        arguments, app_command = arguments[:separator], arguments[separator + 1:]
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
            if options.command is None:
                parser().print_help()
                return 0
        options.app_command = app_command
        payload, code = _route(options, arguments)
        action = options.command
        if action == "proxy":
            action = f"proxy-{options.proxy_action}"
        return emit(payload, json_output, code, action=action, verbose=options.verbose,
                    no_color=options.no_color)
    except VpnError as error:
        return emit({"message": str(error)}, json_output, error.exit_code,
                    no_color="--no-color" in arguments)


if __name__ == "__main__":
    raise SystemExit(main())
