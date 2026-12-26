from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.linux.wireguard import client_public_key
from vpn_manager.services.private_keys import KeyStore, PrivateKey
from vpn_manager.wg_config import WireGuardConfig, parse_wireguard, validate_proxy_port

PROFILE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,10}")
RESOURCE_PREFIX = "vpm-"


def validate_profile_name(name: str) -> str:
    if not isinstance(name, str) or not PROFILE_NAME.fullmatch(name) or name.endswith("-"):
        raise InputError("Nama profil harus 1–11 karakter huruf kecil, angka atau tanda hubung.")
    return name


def resource_name(profile: str) -> str:
    return RESOURCE_PREFIX + validate_profile_name(profile)


def validate_label(label: str) -> str:
    if not isinstance(label, str) or len(label) > 80 or (label and not label.isprintable()):
        raise InputError("Label harus berupa teks biasa, maksimal 80 karakter.")
    return label


@dataclass(frozen=True)
class Profile:
    name: str
    wireguard: WireGuardConfig
    label: str = ""
    port: int | None = None
    replacement_pending: bool = False
    key_id: str | None = None

    def public(self) -> dict[str, Any]:
        report = {"profile": self.name, "label": self.label, "proxy_port": self.port}
        if self.replacement_pending:
            report["replacement_pending"] = True
        return report


class ProfileStore:
    def __init__(self, directory: Path | None = None) -> None:
        self.directory = config.PROFILES_DIR if directory is None else directory
        self.keys = KeyStore(self.directory / "keys")

    def _path(self, name: str) -> Path:
        return self.directory / (validate_profile_name(name) + ".json")

    def _backup_path(self, name: str) -> Path:
        return self.directory / (validate_profile_name(name) + ".previous.json")

    def _load(self, name: str, path: Path) -> Profile:
        if not path.exists():
            raise InputError("Profil VPN tidak ditemukan. Jalankan vpn list.")
        return self._decode(name, config.read_json(path))

    def _decode(self, name: str, data: dict) -> Profile:
        try:
            port = data["port"]
            if port is not None and type(port) is not int:
                raise ValueError
            key_id = data.get("key_id")
            settings = parse_wireguard(
                data["wireguard"].encode(), allow_missing_key=key_id is not None
            )
            if key_id is not None:
                if not isinstance(key_id, str) or settings.private_key:
                    raise ValueError
                settings = replace(settings, private_key=self.keys.get(key_id).value)
            return Profile(
                name,
                settings,
                validate_label(data["label"]),
                validate_proxy_port(port) if port is not None else None,
                key_id=key_id,
            )
        except (AttributeError, KeyError, TypeError, ValueError, InputError):
            raise VpnError("Berkas profil rusak. Periksa profil dari akun pemilik.") from None

    def get(self, name: str) -> Profile:
        profile = self._load(name, self._path(name))
        return replace(profile, replacement_pending=self._backup_path(name).exists())

    def list(self) -> list[Profile]:
        return [
            self.get(path.stem)
            for path in sorted(self.directory.glob("*.json"))
            if PROFILE_NAME.fullmatch(path.stem) and not path.stem.endswith("-")
        ]

    def _profile_paths(self) -> list[tuple[str, Path]]:
        paths = []
        for path in sorted(self.directory.glob("*.json")):
            name = path.stem.removesuffix(".previous")
            if PROFILE_NAME.fullmatch(name) and not name.endswith("-"):
                paths.append((name, path))
        return paths

    def key_references(self) -> dict[str, list[str]]:
        references: dict[str, set[str]] = {}
        for name, path in self._profile_paths():
            profile = self._load(name, path)
            key_id = profile.key_id or client_public_key(profile.wireguard.private_key)
            references.setdefault(key_id, set()).add(name)
            if path.name.endswith(".previous.json"):
                candidate = config.read_json(path).get("replacement_key_id")
                if candidate is not None:
                    if not isinstance(candidate, str):
                        raise VpnError("Invalid replacement key reference. Check profile recovery.")
                    key = self.keys.get(candidate)
                    references.setdefault(key.public_key, set()).add(name)
        return {key_id: sorted(names) for key_id, names in references.items()}

    def validate_conflicts(self, candidate: Profile, *, port_only: bool = False) -> None:
        profiles = self.list()
        for existing in profiles:
            if existing.name == candidate.name:
                continue
            if candidate.port is not None and existing.port == candidate.port:
                raise InputError("Port proxy sudah tercatat untuk profil lain.")

        # Keep profile changes out of an unfinished replacement transaction.
        if not port_only:
            for existing in profiles:
                if existing.replacement_pending:
                    raise BusyError(
                        f"Pemulihan {existing.name} belum selesai. Jalankan vpn down "
                        f"{existing.name} sebelum mengimpor atau mengganti konfigurasi."
                    )

    def add(
        self,
        name: str,
        data: bytes,
        label: str,
        port: str | None,
        *,
        stored_key: str | None = None,
        new_key_name: str | None = None,
        new_key: str = "",
    ) -> Profile:
        profile, key, created = self.prepare_import(
            name,
            data,
            label,
            port,
            stored_key=stored_key,
            new_key_name=new_key_name,
            new_key=new_key,
        )
        return self.save_import(profile, key, created)

    def prepare_import(
        self,
        name: str,
        data: bytes,
        label: str,
        port: str | None,
        *,
        stored_key: str | None = None,
        new_key_name: str | None = None,
        new_key: str = "",
    ) -> tuple[Profile, PrivateKey, bool]:
        if self._path(name).exists():
            raise InputError("Nama profil sudah dipakai. Pilih nama lain atau gunakan vpn replace.")
        settings = parse_wireguard(data, allow_missing_key=True)
        if (
            settings.private_key
            and (stored_key is not None or new_key_name is not None)
            or stored_key is not None
            and new_key_name is not None
        ):
            raise InputError("Choose only one source for the WireGuard private key.")
        profile = Profile(
            name,
            settings,
            validate_label(label),
            validate_proxy_port(port) if port is not None else None,
        )
        self.validate_conflicts(profile)
        if stored_key is not None:
            key, created = self.keys.by_name(stored_key), False
        elif new_key_name is not None:
            key, created = self.keys.prepare(new_key, new_key_name)
        elif settings.private_key:
            key, created = self.keys.prepare(settings.private_key, name, automatic_name=True)
        else:
            raise InputError(
                "Select a saved private key with --key NAME or add one with --new-key NAME."
            )
        return profile, key, created

    def save_import(self, profile: Profile, key: PrivateKey, created: bool) -> Profile:
        return self._save_with_key(profile, self._path(profile.name), key, created)

    def _save_with_key(
        self,
        profile: Profile,
        path: Path,
        key: PrivateKey,
        created: bool,
        *,
        replacement_key_id: str | None = None,
    ) -> Profile:
        source = profile.wireguard.without_private_key()
        record = {
            "wireguard": source,
            "key_id": key.public_key,
            "port": profile.port,
            "label": profile.label,
        }
        if replacement_key_id is not None:
            record["replacement_key_id"] = replacement_key_id
        try:
            if created:
                self.keys.save(key)
            config.write_json(path, record)
        except (OSError, VpnError):
            # A failed directory fsync can be reported after the profile is visible.
            # In that case, keep its key so the published profile stays usable.
            if created and not path.exists():
                self.keys.delete(key, missing_ok=True)
            raise
        settings = replace(profile.wireguard, source=source, private_key=key.value)
        return replace(profile, wireguard=settings, key_id=key.public_key)

    def _save(self, profile: Profile, path: Path) -> Profile:
        key, created = self.keys.prepare(
            profile.wireguard.private_key, profile.name, automatic_name=True
        )
        return self._save_with_key(profile, path, key, created)

    def save(self, profile: Profile) -> Profile:
        return self._save(profile, self._path(profile.name))

    def restore_snapshot(self, name: str, record: dict) -> Profile:
        return self.save(self._decode(name, record))

    def begin_replacement(self, profile: Profile, candidate: Profile | None = None) -> None:
        backup = self._backup_path(profile.name)
        if backup.exists():
            raise VpnError("Ada pemulihan profil tertunda. Jalankan vpn down untuk profil ini.")
        if candidate is None:
            self._save(profile, backup)
            return
        key, created = self.keys.prepare(
            candidate.wireguard.private_key,
            profile.name,
            automatic_name=True,
        )
        try:
            if created:
                self.keys.save(key)
            previous, previous_created = self.keys.prepare(
                profile.wireguard.private_key,
                profile.name,
                automatic_name=True,
            )
            # The candidate can still be live after the old profile file is restored.
            self._save_with_key(
                profile, backup, previous, previous_created, replacement_key_id=key.public_key
            )
        except (OSError, VpnError):
            if created and not backup.exists():
                self.keys.delete(key, missing_ok=True)
            raise

    def restore_previous(self, name: str) -> Profile:
        previous = self._load(name, self._backup_path(name))
        return self.save(previous)

    def finish_replacement(self, name: str) -> None:
        # The active profile is already durable. Persist removal of the old key reference.
        self._backup_path(name).unlink()
        config.sync_directory(self.directory)

    def relabel(self, name: str, label: str) -> Profile:
        profile = replace(self.get(name), label=validate_label(label))
        return self.save(profile)

    def delete(self, profile: Profile) -> None:
        self._path(profile.name).unlink()
        config.sync_directory(self.directory)

    def migrate(self) -> None:
        """Stage all legacy profiles and recovery copies before publishing either tree."""
        stage = self.directory.with_name(f".{self.directory.name}-migration")
        if stage.exists():
            config.sync_directory(stage.parent)
            shutil.rmtree(stage)
        legacy = []
        for name, path in self._profile_paths():
            profile = self._load(name, path)
            if profile.key_id is None:
                legacy.append((profile, path))
        if not legacy:
            return
        names = {path.name for _, path in legacy}
        exchanged = False
        try:
            shutil.copytree(
                self.directory,
                stage,
                symlinks=True,
                copy_function=os.link,
                ignore=lambda directory, _: names if Path(directory) == self.directory else (),
            )
            staged = ProfileStore(stage)
            for profile, path in legacy:
                staged._save(profile, stage / path.name)
            if staged.keys.directory.exists():
                config.sync_directory(staged.keys.directory)
            config.sync_directory(stage)
            config.sync_directory(stage.parent)
            config.exchange_directories(self.directory, stage)
            exchanged = True
            config.sync_directory(stage.parent)
        except (OSError, VpnError):
            if not exchanged and stage.exists():
                shutil.rmtree(stage)
            raise
        shutil.rmtree(stage)
        config.sync_directory(stage.parent)
