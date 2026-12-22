import argparse

from vpn_manager.errors import InputError


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise InputError("Perintah atau pilihan tidak valid. Lihat vpn --help.")


def parser() -> ArgumentParser:
    main = ArgumentParser(prog="vpn", description="Kelola profil WireGuard di Ubuntu.")
    main.add_argument("--json", action="store_true", help="Keluarkan satu objek JSON.")
    commands = main.add_subparsers(dest="command")
    commands.add_parser("doctor", help="Periksa mesin tanpa mengubah jaringan.")
    return main


def parse_arguments(arguments: list[str]) -> argparse.Namespace:
    json_output = "--json" in arguments
    options = parser().parse_args([arg for arg in arguments if arg != "--json"])
    options.json = json_output
    return options
