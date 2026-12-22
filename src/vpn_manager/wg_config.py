import base64
import binascii
import ipaddress
import re
from dataclasses import dataclass, field

from vpn_manager.errors import InputError

MAX_CONFIG_BYTES = 16_384
WG_FIELDS = {
    "Interface": {"PrivateKey", "Address", "DNS", "MTU"},
    "Peer": {"PublicKey", "PresharedKey", "Endpoint", "AllowedIPs", "PersistentKeepalive"},
}
HOST_LABEL = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")

IPV4_DEFAULT = "0.0.0.0/0"
IPV6_DEFAULT = "::/0"


@dataclass(frozen=True)
class WireGuardConfig:
    source: str = field(repr=False)
    private_key: str = field(repr=False)
    peer_key: str = field(repr=False)
    preshared_key: str | None = field(repr=False)
    addresses: tuple[str, ...]
    nameservers: tuple[str, ...]
    allowed_ips: tuple[str, ...]
    endpoint_host: str
    endpoint_port: int
    keepalive: int
    mtu: int | None

    @property
    def has_ipv6(self) -> bool:
        return IPV6_DEFAULT in self.allowed_ips and any(":" in ip for ip in self.addresses)

    def setconf(self, numeric_endpoint: str, *, fwmark: str | None = None) -> bytes:
        lines = ["[Interface]", f"PrivateKey = {self.private_key}"]
        if fwmark is not None:
            lines.append(f"FwMark = {fwmark}")
        lines.extend(("[Peer]", f"PublicKey = {self.peer_key}"))
        if self.preshared_key:
            lines.append(f"PresharedKey = {self.preshared_key}")
        lines.extend([
            f"AllowedIPs = {', '.join(self.allowed_ips)}",
            f"Endpoint = {numeric_endpoint}",
            f"PersistentKeepalive = {self.keepalive}",
        ])
        return ("\n".join(lines) + "\n").encode("ascii")


def _parse_fields(source: str) -> dict[str, dict[str, str]]:
    sections: dict[str, dict[str, str]] = {}
    section = ""
    for line in source.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            if section not in WG_FIELDS or section in sections:
                raise InputError("Gunakan satu bagian Interface dan satu Peer.")
            sections[section] = {}
            continue
        name, separator, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if not separator or section not in sections or name not in WG_FIELDS[section]:
            raise InputError("Konfigurasi memuat parameter WireGuard yang belum didukung.")
        if name in sections[section] or not value:
            raise InputError("Konfigurasi WireGuard memuat nilai kosong atau berulang.")
        sections[section][name] = value
    if set(sections) != set(WG_FIELDS):
        raise InputError("Berkas harus berisi bagian Interface dan Peer.")
    return sections


def _key(value: str, name: str) -> str:
    try:
        decoded = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        decoded = b""
    if len(decoded) != 32 or not any(decoded) or base64.b64encode(decoded).decode() != value:
        raise InputError(f"Format {name} WireGuard tidak valid.")
    return value


def _integer(value: str, name: str, minimum: int, maximum: int) -> int:
    if not re.fullmatch(r"[0-9]{1,5}", value) or not minimum <= int(value) <= maximum:
        raise InputError(f"{name} harus berupa angka {minimum} sampai {maximum}.")
    return int(value)


def validate_proxy_port(value: str | int) -> int:
    return _integer(str(value), "Port proxy", 1024, 65535)


def _usable_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return not (
        address.is_unspecified or address.is_loopback or address.is_multicast
        or address.is_link_local or address.is_reserved
        or (isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped)
    )


def _endpoint(value: str) -> tuple[str, int]:
    match = re.fullmatch(r"(?:\[([0-9a-fA-F:.]+)\]|([a-zA-Z0-9.-]+)):([0-9]+)", value)
    if not match:
        raise InputError("Endpoint harus berisi alamat server dan port WireGuard.")
    ipv6, address, port = match.groups()
    host = ipv6 or address
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        labels = host.rstrip(".").split(".")
        if ipv6 or len(host.rstrip(".")) > 253 or len(labels) < 2 or not all(
            HOST_LABEL.fullmatch(label) for label in labels
        ) or all(char in "0123456789." for char in host):
            raise InputError("Nama server WireGuard tidak valid.") from None
    else:
        if not _usable_address(ip):
            raise InputError("Endpoint WireGuard tidak boleh memakai alamat lokal khusus.")
        host = str(ip)
    return host, _integer(port, "Port endpoint", 1, 65535)


def _validate_networks(
    interface: dict[str, str], peer: dict[str, str]
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    try:
        raw_addresses = interface.get("Address", "").split(",")
        if any("/" not in address or "%" in address for address in raw_addresses):
            raise ValueError
        addresses = tuple(ipaddress.ip_interface(value.strip()) for value in raw_addresses)
        servers = tuple(ipaddress.ip_address(value.strip())
                        for value in interface.get("DNS", "").split(","))
        raw_allowed = peer.get("AllowedIPs", "").split(",")
        if any("/" not in network for network in raw_allowed):
            raise ValueError
        allowed = tuple(ipaddress.ip_network(value.strip()) for value in raw_allowed)
    except ValueError:
        raise InputError("Address, DNS atau AllowedIPs WireGuard tidak valid.") from None
    if not all(_usable_address(address.ip) for address in addresses):
        raise InputError("Address WireGuard memuat alamat lokal khusus.")
    if not 1 <= len(servers) <= 3 or not all(
        _usable_address(server) and "%" not in str(server) for server in servers
    ):
        raise InputError("DNS harus berisi 1 sampai 3 alamat resolver non-loopback.")
    if not any(address.version == 4 for address in addresses) or not any(
        str(network) == IPV4_DEFAULT for network in allowed
    ):
        raise InputError("Profil memerlukan alamat IPv4 dan AllowedIPs 0.0.0.0/0.")
    supports_ipv6 = any(address.version == 6 for address in addresses) and any(
        str(network) == IPV6_DEFAULT for network in allowed
    )
    if any(server.version == 6 for server in servers) and not supports_ipv6:
        raise InputError("Resolver IPv6 memerlukan alamat dan rute IPv6 melalui WireGuard.")
    return tuple(map(str, addresses)), tuple(map(str, servers)), tuple(map(str, allowed))


def parse_wireguard(data: bytes) -> WireGuardConfig:
    if not data or len(data) > MAX_CONFIG_BYTES:
        raise InputError("Ukuran berkas WireGuard tidak valid.")
    try:
        source = data.decode("utf-8-sig")
    except UnicodeError:
        raise InputError("Berkas WireGuard harus berupa teks UTF-8.") from None
    if any(not character.isprintable() and character not in "\t\r\n" for character in source):
        raise InputError("Berkas WireGuard memuat karakter yang tidak valid.")
    sections = _parse_fields(source)
    interface, peer = sections["Interface"], sections["Peer"]
    addresses, nameservers, allowed = _validate_networks(interface, peer)
    host, port = _endpoint(peer.get("Endpoint", ""))
    mtu = _integer(interface["MTU"], "MTU", 1280, 65535) if "MTU" in interface else None
    return WireGuardConfig(
        source, _key(interface.get("PrivateKey", ""), "PrivateKey"),
        _key(peer.get("PublicKey", ""), "PublicKey"),
        _key(peer["PresharedKey"], "PresharedKey") if "PresharedKey" in peer else None,
        addresses, nameservers, allowed, host, port,
        _integer(peer.get("PersistentKeepalive", "0"), "PersistentKeepalive", 0, 65535),
        mtu,
    )
