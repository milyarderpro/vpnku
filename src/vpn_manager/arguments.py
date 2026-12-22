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
    commands.add_parser("status", help="Periksa keadaan koneksi.")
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
    return main


def parse_arguments(arguments: list[str]) -> argparse.Namespace:
    json_output = "--json" in arguments
    options = parser().parse_args([arg for arg in arguments if arg != "--json"])
    options.json = json_output
    return options
