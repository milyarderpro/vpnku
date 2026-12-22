import argparse
import json
import os
import sys
from io import BytesIO
from typing import Any, BinaryIO

from vpn_manager import config
from vpn_manager.arguments import parse_arguments
from vpn_manager.errors import InputError, PermissionError, VpnError
from vpn_manager.linux import systemd
from vpn_manager.services import connections
from vpn_manager.services.profiles import ProfileStore
from vpn_manager.wg_config import MAX_CONFIG_BYTES

READ_ACTIONS = {"list", "info", "status", "logs"}
CHANGE_ACTIONS = {"import", "label", "replace", "delete", "up", "down", "restart"}


def check_owner() -> None:
    """Accept an installed owner's sudo request or a direct root invocation."""
    if os.geteuid() != 0:
        raise PermissionError("Operasi ini memerlukan akses admin VPN Manager.")
    caller = os.environ.get("SUDO_UID")
    if caller is not None and caller != str(config.owner_uid()):
        raise PermissionError("Hanya pemilik VPN Manager yang boleh menjalankan operasi ini.")


def _read_action(options: argparse.Namespace, store: ProfileStore) -> dict[str, Any]:
    if options.command == "list":
        return {"profiles": [profile.public() for profile in store.list()]}
    if options.command == "status":
        return {"host_network": "jaringan bawaan",
                "profiles": [connections.inspect(profile) for profile in store.list()]}
    profile = store.get(options.profile)
    if options.command == "logs":
        return {**profile.public(), "events": systemd.read_journal(
            connections.network_unit(profile.name)
        )}
    return profile.public()


def _supplied_config(options: argparse.Namespace, stream: BinaryIO) -> bytes:
    if options.file != "-":
        raise InputError("Impor harus membaca berkas dari akun pengguna.")
    return stream.read(MAX_CONFIG_BYTES + 1)


def _change(
    options: argparse.Namespace, store: ProfileStore, stream: BinaryIO
) -> dict[str, Any]:
    action = options.command
    if action == "import":
        return store.add(
            options.profile, _supplied_config(options, stream), options.label, options.port
        ).public()
    if action == "label":
        return store.relabel(options.profile, options.label).public()
    profile = store.get(options.profile)
    if action == "replace":
        return connections.replace_config(store, profile, _supplied_config(options, stream)).public()
    if action == "delete":
        connections.stop(profile.name)
        store.delete(profile)
        return {"profile": profile.name, "message": "Profil dihapus."}
    operation = {"up": connections.start, "down": connections.stop, "restart": connections.restart}
    operation[action](profile.name)
    return connections.inspect(profile)


def main() -> int:
    try:
        check_owner()
        arguments = sys.argv[1:]
        if "-h" in arguments or "--help" in arguments:
            raise InputError("Lihat bantuan melalui vpn --help.")
        options = parse_arguments(arguments)
        if options.command not in READ_ACTIONS | CHANGE_ACTIONS:
            raise InputError("Operasi admin tidak tersedia.")
        store = ProfileStore()
        if options.command in CHANGE_ACTIONS:
            config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
            # Read through the bounded pipe before acquiring the network lock.
            data = _supplied_config(options, sys.stdin.buffer) if options.command in {
                "import", "replace"
            } else b""
            with config.change_lock():
                result = _change(options, store, BytesIO(data))
        else:
            result = _read_action(options, store)
        code = 0
    except VpnError as error:
        result, code = {"message": str(error)}, error.exit_code
    except OSError:
        result, code = {"message": "Operasi sistem gagal. Periksa izin dan vpn doctor."}, 1
    print(json.dumps({"schema_version": 1, **result}, ensure_ascii=False))
    return code
