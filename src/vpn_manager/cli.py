import contextlib
import io
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

from vpn_manager.arguments import parse_arguments, parser
from vpn_manager.errors import InputError, PermissionError, VpnError
from vpn_manager.linux.commands import run
from vpn_manager.services.doctor import diagnose
from vpn_manager.wg_config import MAX_CONFIG_BYTES

ADMIN_EXECUTABLE = "/usr/local/libexec/vpn-manager-admin"
ADMIN_TIMEOUT_SECONDS = 420


def _format_value(value: Any) -> str:
    if isinstance(value, bool):
        return "ya" if value else "tidak"
    if value is None:
        return "belum diketahui"
    if isinstance(value, list):
        return ", ".join(map(str, value)) or "—"
    return str(value)


def _show_details(payload: dict[str, Any]) -> None:
    labels = {
        "profile": "Profil", "profiles": "Daftar profil", "label": "Label",
        "proxy_port": "Port SOCKS5", "desired_up": "Diminta tersambung",
        "tunnel_unit": "Layanan tunnel", "tunnel_link": "Antarmuka tunnel",
        "host_network": "Mode jaringan host", "host_network_status": "Verifikasi jalur host",
        "os": "Sistem operasi", "replacement_pending": "Pemulihan konfigurasi tertunda",
        "wireguard": "WireGuard", "network_namespace": "Network namespace",
        "missing_packages": "Paket yang perlu dipasang", "dns": "DNS host",
        "firewall_tables": "Jumlah tabel firewall", "occupied_ports": "Port terpakai",
        "admin_services": "Layanan administrasi", "admin_ports": "Port administrasi",
        "hints": "Langkah perbaikan", "events": "Catatan layanan",
        "state": "Status", "ready": "Siap", "reasons": "Alasan",
        "route_protected": "Rute terlindungi", "public_ip": "IP publik",
        "tunnel_public_ip": "IP dari tunnel", "proxy_public_ip": "IP dari proxy",
        "proxy": "Alamat SOCKS5", "proxy_unit": "Layanan proxy",
        "proxy_listening": "Proxy merespons", "dns_check": "Cek DNS tunnel",
        "proxy_dns_check": "Cek DNS proxy", "verified_at": "Waktu verifikasi",
        "duplicates": "Profil dengan IP sama", "uniqueness": "Keunikan IP",
        "last_handshake": "Handshake terakhir (detik Unix)",
        "checked_at": "Waktu pemeriksaan", "is_connected": "Terbukti tersambung",
    }
    if "message" in payload:
        print(payload["message"])
    for key, value in payload.items():
        if key == "message":
            continue
        if key == "host_network_status" and value == "unverified":
            value = "belum terverifikasi"
        if key == "host_ip_check":
            state = {
                "not_checked": "belum diperiksa",
                "failed": "pengukuran gagal",
                "verified": value["public_ip"],
            }.get(value["state"], "belum diketahui")
            print(f"IPv4 publik host → {state}")
            if value["checked_at"]:
                print(f"Waktu cek IP host → {value['checked_at']}")
            continue
        if key == "duplicate_check":
            state = {
                "not_checked": "belum diperiksa", "verified": "berbeda",
                "duplicate": "ada IP duplikat", "unverified": "ada IP belum terverifikasi",
                "no_active_profiles": "belum ada profil aktif",
            }.get(value["state"], "belum diketahui")
            print(f"Pemeriksaan IP unik → {state}")
            continue
        if key == "profiles":
            if not value:
                print("Belum ada profil VPN.")
            for profile in value:
                print()
                _show_details(profile)
            continue
        if key in {"hints", "events"}:
            for line in value:
                print(f"- {line}")
            continue
        print(f"{labels.get(key, key)} → {_format_value(value)}")


def emit(payload: dict[str, Any], json_output: bool, exit_code: int) -> int:
    if json_output:
        print(json.dumps({"schema_version": 1, **payload}, ensure_ascii=False))
    elif "message" in payload and exit_code:
        print(payload["message"], file=sys.stderr)
    else:
        _show_details(payload)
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
    data = None
    if options.command == "import":
        data = _read_import(options.file)
        arguments = ["import", "-", options.profile, f"--label={options.label}"]
        if options.port is not None:
            arguments.append(f"--port={options.port}")
    elif options.command == "replace":
        data = _read_import(options.file)
        arguments = ["replace", options.profile, "-"]
    return _call_admin([arg for arg in arguments if arg != "--json"], data)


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
        return emit(payload, json_output, code)
    except VpnError as error:
        return emit({"message": str(error)}, json_output, error.exit_code)


if __name__ == "__main__":
    raise SystemExit(main())
