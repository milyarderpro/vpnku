import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, VpnError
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

    def public(self) -> dict[str, Any]:
        report = {"profile": self.name, "label": self.label, "proxy_port": self.port}
        if self.replacement_pending:
            report["replacement_pending"] = True
        return report


class ProfileStore:
    def __init__(self, directory: Path = config.PROFILES_DIR) -> None:
        self.directory = directory

    def _path(self, name: str) -> Path:
        return self.directory / (validate_profile_name(name) + ".json")

    def _backup_path(self, name: str) -> Path:
        return self.directory / (validate_profile_name(name) + ".previous.json")

    def _load(self, name: str, path: Path) -> Profile:
        if not path.exists():
            raise InputError("Profil VPN tidak ditemukan. Jalankan vpn list.")
        data = config.read_json(path)
        try:
            port = data["port"]
            if port is not None and type(port) is not int:
                raise ValueError
            return Profile(
                name, parse_wireguard(data["wireguard"].encode("utf-8")),
                validate_label(data["label"]),
                validate_proxy_port(port) if port is not None else None,
            )
        except (AttributeError, KeyError, TypeError, ValueError, InputError):
            raise VpnError("Berkas profil rusak. Periksa profil dari akun pemilik.") from None

    def get(self, name: str) -> Profile:
        profile = self._load(name, self._path(name))
        return replace(profile, replacement_pending=self._backup_path(name).exists())

    def list(self) -> list[Profile]:
        return [self.get(path.stem) for path in sorted(self.directory.glob("*.json"))
                if PROFILE_NAME.fullmatch(path.stem) and not path.stem.endswith("-")]

    def validate_conflicts(self, candidate: Profile, *, port_only: bool = False) -> None:
        profiles = self.list()
        for existing in profiles:
            if existing.name == candidate.name:
                continue
            keys = {existing.wireguard.private_key}
            if existing.replacement_pending:
                previous = self._load(existing.name, self._backup_path(existing.name))
                keys.add(previous.wireguard.private_key)
            if candidate.wireguard.private_key in keys:
                raise InputError(
                    "Kunci WireGuard sudah dipakai profil lain. Gunakan kunci berbeda."
                )
            if candidate.port is not None and existing.port == candidate.port:
                raise InputError("Port proxy sudah tercatat untuk profil lain.")

        # Rollback may have restored both files before the candidate stopped.
        # Its live key then cannot be inferred from either file.
        if not port_only:
            for existing in profiles:
                if existing.replacement_pending:
                    raise BusyError(
                        f"Pemulihan {existing.name} belum selesai. Jalankan vpn down "
                        f"{existing.name} sebelum mengimpor atau mengganti konfigurasi."
                    )

    def add(self, name: str, data: bytes, label: str, port: str | None) -> Profile:
        if self._path(name).exists():
            raise InputError("Nama profil sudah dipakai. Pilih nama lain atau gunakan vpn replace.")
        profile = Profile(name, parse_wireguard(data), validate_label(label),
                          validate_proxy_port(port) if port is not None else None)
        self.validate_conflicts(profile)
        self.save(profile)
        return profile

    def _save(self, profile: Profile, path: Path) -> None:
        config.write_json(path, {
            "wireguard": profile.wireguard.source,
            "port": profile.port,
            "label": profile.label,
        })

    def save(self, profile: Profile) -> None:
        self._save(profile, self._path(profile.name))

    def begin_replacement(self, profile: Profile) -> None:
        backup = self._backup_path(profile.name)
        if backup.exists():
            raise VpnError("Ada pemulihan profil tertunda. Jalankan vpn down untuk profil ini.")
        self._save(profile, backup)

    def restore_previous(self, name: str) -> Profile:
        previous = self._load(name, self._backup_path(name))
        self.save(previous)
        return previous

    def finish_replacement(self, name: str) -> None:
        # The active profile is already durable. Unlinking is the commit point:
        # if interrupted, a backup that reappears can safely trigger recovery.
        self._backup_path(name).unlink()

    def relabel(self, name: str, label: str) -> Profile:
        profile = replace(self.get(name), label=validate_label(label))
        self.save(profile)
        return profile

    def delete(self, profile: Profile) -> None:
        self._path(profile.name).unlink()
        config.sync_directory(self.directory)
