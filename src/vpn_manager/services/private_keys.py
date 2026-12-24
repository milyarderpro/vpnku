"""Root-only storage for reusable WireGuard client keys."""

from __future__ import annotations

import re
import stat
from dataclasses import dataclass, field
from os import geteuid
from pathlib import Path
from typing import Any

from vpn_manager import config
from vpn_manager.errors import InputError, VpnError
from vpn_manager.linux.wireguard import client_public_key
from vpn_manager.wg_config import validate_private_key, validate_public_key

NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}")
FILENAME = re.compile(r"[A-Za-z0-9_-]{43}\.key")
PUBLIC_TO_FILENAME = str.maketrans("+/", "-_")
FILENAME_TO_PUBLIC = str.maketrans("-_", "+/")


def validate_name(name: str) -> str:
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise InputError("Key name must be 1–32 letters, digits, hyphens or underscores.")
    return name


@dataclass(frozen=True)
class PrivateKey:
    name: str
    public_key: str
    value: str = field(repr=False)

    def public(self, profiles: list[str]) -> dict[str, Any]:
        return {"name": self.name, "public_key": self.public_key, "profiles": profiles}


class KeyStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _path(self, public_key: str) -> Path:
        filename = validate_public_key(public_key)[:-1].translate(PUBLIC_TO_FILENAME)
        return self.directory / (filename + ".key")

    def _check_directory(self) -> None:
        details = self.directory.lstat()
        if (
            not stat.S_ISDIR(details.st_mode)
            or stat.S_IMODE(details.st_mode) != 0o700
            or details.st_uid != geteuid()
        ):
            raise VpnError("Private key directory permissions are invalid.")

    def get(self, public_key: str) -> PrivateKey:
        path = self._path(public_key)
        try:
            self._check_directory()
            details = path.lstat()
            if (
                not stat.S_ISREG(details.st_mode)
                or stat.S_IMODE(details.st_mode) != 0o600
                or details.st_uid != geteuid()
            ):
                raise VpnError("Private key file permissions are invalid.")
            with path.open(encoding="ascii") as stream:
                name, value = stream.read(80).splitlines()
            return PrivateKey(validate_name(name), public_key, validate_private_key(value))
        except (OSError, ValueError, InputError):
            raise VpnError("Private key could not be read. Check VPN Manager storage.") from None

    def list(self) -> list[PrivateKey]:
        try:
            self._check_directory()
        except FileNotFoundError:
            return []
        keys = [
            self.get(path.stem.translate(FILENAME_TO_PUBLIC) + "=")
            for path in self.directory.iterdir()
            if FILENAME.fullmatch(path.name)
        ]
        return sorted(keys, key=lambda key: key.name)

    def by_name(self, name: str) -> PrivateKey:
        validate_name(name)
        for key in self.list():
            if key.name == name:
                return key
        raise InputError("Private key name not found. Run vpn keys list.")

    def prepare(
        self, value: str, name: str, *, automatic_name: bool = False
    ) -> tuple[PrivateKey, bool]:
        validate_name(name)
        public_key = client_public_key(value)
        keys = self.list()
        for key in keys:
            if key.public_key == public_key:
                return key, False
        names = {key.name for key in keys}
        if automatic_name:
            stem, suffix = name, 1
            while name in names:
                suffix += 1
                name = f"{stem}-{suffix}"
        if name in names:
            raise InputError("Private key name is already in use.")
        return PrivateKey(name, public_key, value), True

    def save(self, key: PrivateKey) -> None:
        self.directory.mkdir(mode=0o700, exist_ok=True)
        self._check_directory()
        config.sync_directory(self.directory.parent)
        config.write_file(self._path(key.public_key), f"{key.name}\n{key.value}\n")

    def rename(self, name: str, new_name: str) -> PrivateKey:
        validate_name(new_name)
        key = self.by_name(name)
        if new_name == name:
            return key
        if any(other.name == new_name for other in self.list()):
            raise InputError("Private key name is already in use.")
        renamed = PrivateKey(new_name, key.public_key, key.value)
        self.save(renamed)
        return renamed

    def delete(self, key: PrivateKey, *, missing_ok: bool = False) -> None:
        if missing_ok and not self.directory.exists():
            return
        self._path(key.public_key).unlink(missing_ok=missing_ok)
        config.sync_directory(self.directory)
