import ipaddress
import json

from vpn_manager.errors import VpnError
from vpn_manager.linux.commands import run
from vpn_manager.linux.socks import LOOPBACK, relay_socket

IP_CHECK_HOST = "api.ipify.org"
CHECK_TIMEOUT_SECONDS = 7


def _read(arguments: list[str]) -> bytes | None:
    try:
        result = run(arguments, check=False, timeout_seconds=CHECK_TIMEOUT_SECONDS + 2)
    except VpnError:
        return None
    return result.stdout if result.returncode == 0 else None


def _public_v4(data: bytes) -> str | None:
    try:
        address = ipaddress.IPv4Address(data.decode("ascii").strip())
    except (UnicodeError, ValueError):
        return None
    return str(address) if address.is_global and not address.is_multicast else None


def lookup_probe_host(name: str) -> str | None:
    return _lookup(["ip", "netns", "exec", name])


def _lookup(prefix: list[str]) -> str | None:
    response = _read([*prefix, "getent", "-s", "dns", "ahostsv4", IP_CHECK_HOST])
    for line in (response or b"").splitlines():
        fields = line.split()
        if fields and (address := _public_v4(fields[0])) is not None:
            return address
    return None


def public_ip(
    *, namespace: str | None = None, address: str | None = None, port: int | None = None
) -> str | None:
    if namespace and address and port is None:
        prefix = ["ip", "netns", "exec", namespace]
        path = ["--resolve", f"{IP_CHECK_HOST}:443:{address}"]
    elif port is not None and namespace is None and address is None:
        prefix = []
        path = ["--socks5-hostname", f"{LOOPBACK}:{port}"]
    else:
        raise ValueError("A protected namespace or a local SOCKS5 port is required")
    return _query_public_ip(prefix, ["--noproxy", "", *path])


def relay_public_ip(profile: str) -> str | None:
    # Curl's IPv4 address-family filter also excludes the Unix transport.
    # The reply is still validated as a public IPv4 by _public_v4().
    return _query_public_ip(
        [], ["--noproxy", "", "--socks5-hostname", f"localhost{relay_socket(profile)}"], ipv4=False
    )


def verify_direct(prefix: list[str]) -> None:
    """Probe with the application's UID, namespace and resolver mounts."""
    address = _lookup(prefix)
    if not address:
        raise VpnError("Direct DNS unavailable. Check the uplink and forwarding firewall.")
    if not _query_public_ip(
        prefix,
        [
            "--noproxy",
            "*",
            "--resolve",
            f"{IP_CHECK_HOST}:443:{address}",
        ],
    ):
        raise VpnError("Direct HTTPS unavailable. Check forwarding and the IP check service.")


def lookup_main_probe(device: str) -> str | None:
    # ResolveRecord already suppresses search domains. systemd 255 rejects NO_SEARCH here.
    response = _read(
        [
            "resolvectl",
            "--cache=no",
            "--legend=no",
            "--protocol=dns",
            f"--interface={device}",
            "--type=A",
            "query",
            IP_CHECK_HOST,
        ]
    )
    for line in (response or b"").splitlines():
        fields = line.split()
        if b"A" in fields:
            index = fields.index(b"A") + 1
            if index < len(fields) and (address := _public_v4(fields[index])):
                return address
    return None


def main_public_ip(device: str, address: str) -> str | None:
    return _query_public_ip(
        [],
        [
            "--noproxy",
            "*",
            "--interface",
            f"if!{device}",
            "--resolve",
            f"{IP_CHECK_HOST}:443:{address}",
        ],
    )


def host_public_ip() -> str | None:
    """Measure host egress through HTTPS without a proxy or a stored baseline."""
    return _query_public_ip([], ["--noproxy", "*"])


def _query_public_ip(prefix: list[str], options: list[str], *, ipv4: bool = True) -> str | None:
    result = _read(
        [
            *prefix,
            "curl",
            "-q",
            *(["--ipv4"] if ipv4 else []),
            "--fail",
            "--silent",
            "--proto",
            "=https",
            "--max-time",
            str(CHECK_TIMEOUT_SECONDS),
            "--max-filesize",
            "64",
            *options,
            f"https://{IP_CHECK_HOST}/",
        ]
    )
    return _public_v4(result) if result else None


def last_handshake(name: str) -> int | None:
    return _handshake(["ip", "netns", "exec", name], name)


def main_last_handshake(device: str) -> int | None:
    return _handshake([], device)


def _handshake(prefix: list[str], device: str) -> int | None:
    output = _read([*prefix, "wg", "show", device, "latest-handshakes"])
    if output:
        fields = output.split()
        if len(fields) == 2 and fields[1].isdigit():
            return int(fields[1]) or None
    return None


def route_guard_present(name: str) -> bool:
    output = _read(
        ["ip", "netns", "exec", name, "nft", "-j", "list", "chain", "inet", "vpn_manager", "output"]
    )
    if not output:
        return False
    try:
        objects = json.loads(output)["nftables"]
        chains = [item["chain"] for item in objects if "chain" in item]
        rules = [item["rule"] for item in objects if "rule" in item]
    except (TypeError, KeyError, ValueError):
        return False
    expected = [
        [
            {"match": {"op": "==", "left": {"meta": {"key": "oifname"}}, "right": device}},
            {"accept": None},
        ]
        for device in ("lo", name)
    ]
    return (
        len(chains) == 1
        and chains[0].get("hook") == "output"
        and chains[0].get("policy") == "drop"
        and [rule.get("expr") for rule in rules] == expected
    )
