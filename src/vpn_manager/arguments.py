import argparse

from vpn_manager.errors import InputError

PROFILE_COMMANDS = {
    "info": "Lihat detail profil.",
    "delete": "Hapus profil.",
    "up": "Sambungkan profil.",
    "down": "Putuskan profil.",
    "restart": "Sambungkan ulang profil.",
    "logs": "Lihat catatan aman untuk profil.",
    "label": "Ubah label profil.",
}


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise InputError("Perintah atau pilihan tidak valid. Lihat vpn --help.")


def parser() -> ArgumentParser:
    main = ArgumentParser(prog="vpn", description="Kelola profil WireGuard di Ubuntu.")
    main.add_argument("--json", action="store_true", help="Keluarkan satu objek JSON.")
    commands = main.add_subparsers(dest="command")
    commands.add_parser("doctor", help="Periksa mesin tanpa mengubah jaringan.")
    commands.add_parser("list", help="Lihat profil yang tersimpan.")
    status = commands.add_parser("status", help="Periksa keadaan koneksi.")
    status.add_argument(
        "--host-ip", action="store_true",
        help="Hubungi api.ipify.org lewat HTTPS untuk mengukur IPv4 publik host.",
    )
    for name, help_text in PROFILE_COMMANDS.items():
        command = commands.add_parser(name, help=help_text)
        command.add_argument("profile")
        if name == "label":
            command.add_argument("label")
    import_config = commands.add_parser("import", help="Impor berkas konfigurasi WireGuard.")
    import_config.add_argument("file")
    import_config.add_argument("profile")
    import_config.add_argument("--label", default="")
    import_config.add_argument("--port")
    replace_config = commands.add_parser("replace", help="Ganti konfigurasi dengan nama tetap.")
    replace_config.add_argument("profile")
    replace_config.add_argument("file")
    for action, text in (("ip", "Periksa IP publik profil."),
                         ("ready", "Periksa kesiapan profil.")):
        check_profile = commands.add_parser(action, help=text)
        check_profile.add_argument("profile")
        if action == "ready":
            check_profile.add_argument("--unique", action="store_true")
    check = commands.add_parser("check", help="Periksa IP dan duplikat antarprofil.")
    check.add_argument("--duplicates", action="store_true")
    proxy = commands.add_parser("proxy", help="Kelola SOCKS5 lokal.")
    proxy_commands = proxy.add_subparsers(dest="proxy_action", required=True)
    proxy_commands.add_parser("list")
    for action in ("add", "start", "stop"):
        proxy_command = proxy_commands.add_parser(action)
        proxy_command.add_argument("profile")
        if action == "add":
            proxy_command.add_argument("port")
    return main


def parse_arguments(arguments: list[str]) -> argparse.Namespace:
    json_output = "--json" in arguments
    options = parser().parse_args([arg for arg in arguments if arg != "--json"])
    options.json = json_output
    return options
