import json
import shutil
import uuid
from pathlib import Path

from vpn_manager import config
from vpn_manager.errors import VpnError
from vpn_manager.linux.commands import run
from vpn_manager.linux.wireguard import TRANSPORT_MARK
from vpn_manager.wg_config import WireGuardConfig

NETNS_DIR = Path("/run/netns")
NETNS_CONFIG_DIR = Path("/etc/netns")


def _inode(path: Path) -> int | None:
    try:
        return path.stat().st_ino
    except FileNotFoundError:
        return None


def _in_namespace(name: str, *arguments: str) -> None:
    run(["ip", "-n", name, *arguments])


def _configure_device(name: str, wireguard: WireGuardConfig, endpoint: str) -> None:
    run(
        ["ip", "netns", "exec", name, "wg", "setconf", name, "/dev/stdin"],
        data=wireguard.setconf(endpoint, fwmark=TRANSPORT_MARK),
    )
    _in_namespace(name, "link", "set", "dev", "lo", "up")
    _in_namespace(name, "link", "set", "dev", name, "addrgenmode", "none")
    if wireguard.mtu:
        _in_namespace(name, "link", "set", "dev", name, "mtu", str(wireguard.mtu))
    for address in wireguard.addresses:
        if ":" not in address or wireguard.has_ipv6:
            _in_namespace(name, "address", "add", address, "dev", name)
    rules = f"""
table inet vpn_manager {{
    chain output {{
        type filter hook output priority filter; policy drop;
        oifname "lo" accept
        oifname "{name}" accept
    }}
}}
"""
    run(["ip", "netns", "exec", name, "nft", "-f", "-"], data=rules.encode("ascii"))
    _in_namespace(name, "link", "set", "dev", name, "up")
    _in_namespace(name, "-4", "route", "replace", "default", "dev", name)
    if wireguard.has_ipv6:
        _in_namespace(name, "-6", "route", "replace", "default", "dev", name)


def _remove_host_device(name: str, alias: str) -> None:
    result = run(["ip", "-j", "-d", "link", "show", "dev", name], check=False)
    if result.returncode:
        if b"does not exist" in result.stderr or b"Cannot find device" in result.stderr:
            return
        raise VpnError("Antarmuka WireGuard di host tidak dapat diperiksa.")
    links = json.loads(result.stdout)
    if links and links[0].get("ifalias") == alias:
        run(["ip", "link", "delete", "dev", name])


def _resolver_paths(name: str) -> tuple[Path, Path]:
    return NETNS_CONFIG_DIR / name, config.RUNTIME_DIR / (name + ".dns")


def _clear_resolver(name: str) -> None:
    link, target = _resolver_paths(name)
    if link.is_symlink() and link.readlink() == target:
        link.unlink()
    if target.exists():
        shutil.rmtree(target)


def _remove_resources(name: str, resources: dict, marker: Path) -> None:
    errors = []
    try:
        _remove_host_device(name, resources["alias"])
    except VpnError as error:
        errors.append(str(error))
    ns = NETNS_DIR / name
    try:
        if resources.get("namespace") is not None and _inode(ns) == resources["namespace"]:
            run(["ip", "netns", "delete", name])
    except VpnError as error:
        errors.append(str(error))
    _clear_resolver(name)
    if errors:
        raise VpnError("Pembersihan jaringan profil belum tuntas. Periksa vpn logs.")
    marker.unlink(missing_ok=True)


def remove_namespace(name: str) -> None:
    marker = config.RUNTIME_DIR / (name + ".json")
    if marker.exists():
        _remove_resources(name, config.read_json(marker), marker)


def create_namespace(name: str, wireguard: WireGuardConfig, endpoint: str) -> None:
    """Keep the WireGuard transport in the host and application routes in the namespace."""
    marker = config.RUNTIME_DIR / (name + ".json")
    ns = NETNS_DIR / name
    resolver_link, resolver_dir = _resolver_paths(name)
    remove_namespace(name)
    owned_link = resolver_link.is_symlink() and resolver_link.readlink() == resolver_dir
    if ns.exists() or ((resolver_link.exists() or resolver_link.is_symlink()) and not owned_link):
        raise VpnError("Nama ruang jaringan sudah dipakai. Pilih nama profil lain.")
    # /run is cleared at reboot. An old managed link in /etc/netns can be reclaimed.
    _clear_resolver(name)
    resources = {"alias": "vpn-manager-" + uuid.uuid4().hex}
    config.write_json(marker, resources)
    try:
        NETNS_CONFIG_DIR.mkdir(exist_ok=True)
        resolver_dir.mkdir(mode=0o700)
        resolver_link.symlink_to(resolver_dir, target_is_directory=True)
        config.write_file(
            resolver_dir / "resolv.conf",
            "".join(f"nameserver {server}\n" for server in wireguard.nameservers)
            + "options timeout:2 attempts:1\n",
            mode=0o644,
        )
        run(["ip", "netns", "add", name])
        resources["namespace"] = _inode(ns)
        config.write_json(marker, resources)
        # WireGuard's UDP socket belongs to the namespace where its device was born.
        run(["ip", "link", "add", "name", name, "alias", resources["alias"], "type", "wireguard"])
        run(["ip", "link", "set", "dev", name, "netns", name])
        _configure_device(name, wireguard, endpoint)
    except (OSError, VpnError):
        _remove_resources(name, resources, marker)
        raise


def resources_present(name: str) -> bool:
    """Detect occupied names, including a stale resolver symlink."""
    resolver_link, resolver_dir = _resolver_paths(name)
    paths = (NETNS_DIR / name, resolver_link, resolver_dir, config.RUNTIME_DIR / (name + ".json"))
    return any(path.exists() or path.is_symlink() for path in paths)


def namespace_exists(name: str) -> bool:
    marker = config.RUNTIME_DIR / (name + ".json")
    if not marker.exists():
        return False
    inode = config.read_json(marker).get("namespace")
    return inode is not None and _inode(NETNS_DIR / name) == inode


def link_is_up(name: str) -> bool:
    if not namespace_exists(name):
        return False
    result = run(["ip", "-n", name, "-j", "link", "show", "dev", name], check=False)
    return not result.returncode and any(
        "UP" in link.get("flags", ()) for link in json.loads(result.stdout)
    )


def create_direct(name: str, gateway: str, peer: str, dns: str) -> None:
    """Use the existing inode/alias ownership checks for cleanup."""
    marker = config.RUNTIME_DIR / (name + ".json")
    resources = {"alias": "vpn-manager-" + uuid.uuid4().hex}
    config.write_json(marker, resources)
    _, directory = _resolver_paths(name)
    directory.mkdir(mode=0o700)
    config.write_file(directory / "resolv.conf", f"nameserver {dns}\n", mode=0o644)
    run(["ip", "netns", "add", name])
    resources["namespace"] = _inode(NETNS_DIR / name)
    config.write_json(marker, resources)
    run(["ip", "link", "add", name, "type", "veth", "peer", "name", "eth0", "netns", name])
    run(["ip", "link", "set", "dev", name, "alias", resources["alias"]])
    run(["ip", "link", "set", "dev", name, "addrgenmode", "none"])
    run(["ip", "addr", "add", gateway + "/30", "dev", name])
    run(["ip", "link", "set", name, "up"])
    _in_namespace(name, "link", "set", "lo", "up")
    _in_namespace(name, "link", "set", "eth0", "addrgenmode", "none")
    _in_namespace(name, "address", "add", peer + "/30", "dev", "eth0")
    _in_namespace(name, "link", "set", "eth0", "up")
    _in_namespace(name, "route", "add", "default", "via", gateway)
    run(
        ["ip", "netns", "exec", name, "nft", "-f", "-"],
        data=b"""
table inet vpn_manager {
    chain output {
        type filter hook output priority filter; policy drop;
        oifname "lo" accept
        meta nfproto ipv4 oifname "eth0" accept
    }
}
""",
    )
