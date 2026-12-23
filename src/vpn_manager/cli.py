import contextlib
import io
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

from vpn_manager.arguments import DISPLAY_FLAGS, SESSION_KEYS, parse_arguments, parser
from vpn_manager.errors import InputError, PermissionError, VpnError
from vpn_manager.linux.commands import run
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


def _route(options: Any, arguments: list[str]) -> tuple[dict[str, Any], int]:
    if options.command == "doctor":
        report = diagnose()
        return report, int(bool(report["missing_packages"]))
    if options.command is None:
        return {"help": parser().format_help()}, 0
    arguments = [arg for arg in arguments if arg not in DISPLAY_FLAGS]
    data = None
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
