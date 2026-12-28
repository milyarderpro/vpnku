import asyncio
import contextlib
import http.server
import io
import json
import os
import socket
import socketserver
import ssl
import struct
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path
from unittest.mock import patch

from vpn_manager import admin, cli, config
from vpn_manager.arguments import parse_arguments
from vpn_manager.errors import BusyError, VpnError
from vpn_manager.linux import (
    commands,
    desktop_apps,
    direct,
    main_guard,
    main_network,
    namespace,
    probes,
    socks,
    systemd,
)
from vpn_manager.services import (
    automatic,
    connections,
    duplicate_ip,
    exclusions,
    main_vpn,
    proxy,
    recovery,
)
from vpn_manager.services.profiles import ProfileStore, resource_name
from vpn_manager.wg_config import parse_wireguard

TUNNEL_ADDRESS = "10.23.0.2"
PEER_ADDRESS = "10.23.0.1"
ECHO_PORT = 17070
IP_CHECK_ADDRESS = "93.184.215.14"
HOST_DNS_ADDRESS = "192.0.2.53"
MAIN_PROFILE = "primary"
TEST_PUBLIC_IPS = {
    "lab-a": "8.8.8.8",
    "lab-b": "1.1.1.1",
    "host": "9.9.9.9",
    MAIN_PROFILE: "8.8.4.4",
    "primary-alt": "8.26.56.26",
}
DNS_NAME = b"echo.vpn-manager.test"
PROFILES = ("lab-a", "lab-b")
TRANSPORT_IPS = ("192.0.2.10", "192.0.2.11", "192.0.2.12")


class Resolver(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        query, connection = self.request
        end = query.index(b"\0", 12) + 1
        question = query[12 : end + 4]
        kind = struct.unpack("!H", query[end : end + 2])[0]
        addresses = ()
        if kind == 1:
            if b"bootstrap" in question:
                addresses = (TRANSPORT_IPS[2],)
            elif b"backup" in question:
                addresses = (TRANSPORT_IPS[1],)
            elif b"retry" in question:
                addresses = TRANSPORT_IPS[:2]
            else:
                addresses = (IP_CHECK_ADDRESS if b"ipify" in question else PEER_ADDRESS,)
        answer = b"".join(
            b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 0, 4) + socket.inet_aton(address)
            for address in addresses
        )
        response = query[:2] + struct.pack("!HHHHH", 0x8180, 1, len(addresses), 0, 0)
        connection.sendto(response + question + answer, self.client_address)


class Echo(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        with contextlib.suppress(ConnectionError):
            while data := self.request.recv(4096):
                self.request.sendall(self.server.marker + b":" + data)


class PublicDatagram(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        data, connection = self.request
        connection.sendto(b"public:" + data, self.client_address)


class PublicIPServer(http.server.ThreadingHTTPServer):
    def server_bind(self) -> None:
        # The fixture starts its DNS server after binding the HTTPS listener.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class PublicIP(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        override = self.server.override
        body = (
            override.read_bytes()
            if override and override.exists()
            else TEST_PUBLIC_IPS[self.server.marker].encode()
        ) + b"\n"
        if self.path == "/chrome-lab":
            title = f"VPN lab {self.server.marker} {body.decode().strip()}"
            body = f"<title>{title}</title><p>{title}</p>".encode()
        self.send_response(200)
        self.send_header(
            "Content-Type", "text/html" if self.path == "/chrome-lab" else "text/plain"
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_values) -> None:
        return


def serve_peer(marker: str, scratch: Path, override: Path | None = None) -> None:
    resolver_address = HOST_DNS_ADDRESS if marker == "host" else PEER_ADDRESS
    with (
        socketserver.UDPServer((resolver_address, 53), Resolver) as resolver,
        PublicIPServer((IP_CHECK_ADDRESS, 443), PublicIP) as api,
        socketserver.ThreadingTCPServer((resolver_address, ECHO_PORT), Echo) as echo,
        socketserver.ThreadingTCPServer((IP_CHECK_ADDRESS, ECHO_PORT), Echo) as public_echo,
    ):
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(scratch / "certificate.pem", scratch / "key.pem")
        api.socket = tls.wrap_socket(api.socket, server_side=True)
        api.marker = marker
        api.override = override
        for server in (echo, public_echo):
            server.daemon_threads = True
            server.marker = marker.encode()
        threads = [
            threading.Thread(target=server.serve_forever, daemon=True)
            for server in (resolver, api, public_echo)
        ]
        for thread in threads:
            thread.start()
        try:
            echo.serve_forever()
        finally:
            resolver.shutdown()
            api.shutdown()
            public_echo.shutdown()
            for thread in threads:
                thread.join()


def start_child(*arguments: str, device: str | None = None) -> subprocess.Popen:
    prefix = ["ip", "netns", "exec", device] if device else []
    return subprocess.Popen(
        [*prefix, sys.executable, __file__, *arguments], stdin=subprocess.DEVNULL
    )


def cleanup_child(child: subprocess.Popen) -> None:
    if child.poll() is None:
        child.terminate()
    try:
        child.wait(timeout=3)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def assert_graceful_shutdown(child: subprocess.Popen) -> None:
    assert child.poll() is None, "Proses proxy sudah berhenti sebelum SIGTERM"
    child.terminate()
    try:
        status = child.wait(timeout=4)
    except subprocess.TimeoutExpired:
        raise AssertionError("Proxy tidak selesai dalam 4 detik setelah SIGTERM") from None
    assert status == 0, f"Proxy keluar dengan status {status}, bukan exit 0"


def assert_peer_closed(client: socket.socket) -> None:
    deadline = time.monotonic() + 1
    try:
        while (remaining := deadline - time.monotonic()) > 0:
            client.settimeout(remaining)
            if not client.recv(65536):
                return
    except ConnectionResetError:
        return
    raise AssertionError("Proxy berhenti tetapi sesi lama belum ditutup")


def wait_for_proxy(port: int, child: subprocess.Popen) -> None:
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and child.poll() is None:
        if socks.socks_responds(port):
            return
        time.sleep(0.1)
    raise AssertionError("SOCKS5 gagal merespons")


def ip(*arguments: str) -> bytes:
    return commands.run(["ip", *arguments]).stdout


def make_client(
    index: int,
    *,
    underlay: str | None = None,
    create_profile_link: bool = True,
    transport_ip: str | None = None,
) -> bytes:
    peer = f"test-peer-{index}"
    device = f"test-wg-{index}"
    endpoint_port = 52101 + index
    keys = [commands.run(["wg", "genkey"]).stdout.strip() for _ in range(2)]
    public = [commands.run(["wg", "pubkey"], data=key + b"\n").stdout.strip() for key in keys]
    ip("netns", "add", peer)
    prefix = ("-n", underlay) if underlay else ()
    ip(*prefix, "link", "add", "name", device, "type", "wireguard")
    ip(*prefix, "link", "set", "dev", device, "netns", peer)
    config_data = (
        b"[Interface]\nPrivateKey = "
        + keys[0]
        + f"\nListenPort = {endpoint_port}\n[Peer]\nPublicKey = ".encode()
        + public[1]
        + f"\nAllowedIPs = {TUNNEL_ADDRESS}/32\n".encode()
    )
    commands.run(
        ["ip", "netns", "exec", peer, "wg", "setconf", device, "/dev/stdin"], data=config_data
    )
    ip("-n", peer, "link", "set", "lo", "up")
    ip("-n", peer, "address", "add", f"{IP_CHECK_ADDRESS}/32", "dev", "lo")
    ip("-n", peer, "address", "add", f"{PEER_ADDRESS}/32", "dev", device)
    ip("-n", peer, "link", "set", device, "up")
    ip("-n", peer, "route", "add", f"{TUNNEL_ADDRESS}/32", "dev", device)
    endpoint = f"{transport_ip or TRANSPORT_IPS[index]}:{endpoint_port}"
    client_config = (
        b"[Interface]\nPrivateKey = "
        + keys[1]
        + f"\nAddress = {TUNNEL_ADDRESS}/32\nDNS = {PEER_ADDRESS}\n[Peer]\nPublicKey = ".encode()
        + public[0]
        + f"\nAllowedIPs = 0.0.0.0/0\nEndpoint = {endpoint}\n".encode()
    )
    if index < len(PROFILES) and create_profile_link:
        resource = resource_name(PROFILES[index])
        namespace.create_namespace(resource, parse_wireguard(client_config), endpoint)
        assert probes.route_guard_present(resource), "Profile firewall was not found"
    return client_config


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind((socks.LOOPBACK, 0))
        return listener.getsockname()[1]


def receive_exact(connection: socket.socket, count: int) -> bytes:
    data = bytearray()
    while len(data) < count:
        fragment = connection.recv(count - len(data))
        if not fragment:
            raise ConnectionError("SOCKS5 menutup koneksi")
        data += fragment
    return bytes(data)


def connect(
    port: int, *, request: int = 1, ipv6: bool = False, literal: bool = False
) -> socket.socket:
    connection = socket.create_connection((socks.LOOPBACK, port), timeout=2)
    try:
        connection.sendall(socks.SOCKS_GREETING)
        assert receive_exact(connection, 2) == socks.SOCKS_ACCEPTED
        address = (
            b"\x04" + socket.inet_pton(socket.AF_INET6, "2001:db8::10")
            if ipv6
            else b"\x03" + bytes([len(DNS_NAME)]) + DNS_NAME
        )
        if literal:
            address = b"\x01" + socket.inet_aton(IP_CHECK_ADDRESS)
        connection.sendall(bytes([5, request, 0]) + address + struct.pack("!H", ECHO_PORT))
        response = receive_exact(connection, 4)
        if response[1]:
            raise ConnectionError("SOCKS5 menolak koneksi")
        size = {1: 4, 4: 16}.get(response[3])
        if size is None:
            size = receive_exact(connection, 1)[0]
        receive_exact(connection, size + 2)
        return connection
    except BaseException:
        connection.close()
        raise


def assert_echo(port: int, profile: str) -> None:
    with connect(port) as client:
        client.sendall(b"ping")
        expected = profile.encode() + b":ping"
        assert receive_exact(client, len(expected)) == expected, "Koneksi memakai profil lain"


def assert_unavailable(action) -> None:
    try:
        with contextlib.closing(action()):
            raise AssertionError("Koneksi yang seharusnya tertutup masih tersedia")
    except OSError:
        return


def assert_old_session_closed(client: socket.socket, *, must_close: bool = False) -> None:
    client.settimeout(0.6)
    try:
        client.sendall(b"after-failure")
        assert not client.recv(4096), "Sesi lama masih mengirim trafik setelah jalur mati"
    except TimeoutError:
        assert not must_close, "Proxy berhenti tetapi sesi lama belum ditutup"
    except OSError:
        return


def network_snapshot() -> tuple[bytes, ...]:
    return (
        ip("-4", "route", "show", "table", "all"),
        ip("-6", "route", "show", "table", "all"),
        ip("-4", "rule", "show"),
        ip("-6", "rule", "show"),
        Path("/etc/resolv.conf").read_bytes(),
        commands.run(["nft", "list", "ruleset"]).stdout,
    )


def run_cli(store: ProfileStore, *args: str, service_state=None) -> tuple[dict, int]:
    def via_admin(arguments: list[str], data: bytes | None) -> tuple[dict, int]:
        reply = io.StringIO()
        stdin = type("Stdin", (), {"buffer": io.BytesIO(data or b"")})()
        with (
            contextlib.redirect_stdout(reply),
            patch.object(sys, "stdin", stdin),
            patch.object(sys, "argv", ["admin", *arguments]),
        ):
            code = admin.main()
        return json.loads(reply.getvalue()), code

    output = io.StringIO()
    with (
        patch.object(admin, "ProfileStore", return_value=store),
        patch.object(admin, "check_owner"),
        patch.object(systemd, "service_state", return_value="active", side_effect=service_state),
        patch.object(cli, "_call_admin", side_effect=via_admin),
        contextlib.redirect_stdout(output),
    ):
        code = cli.main([*args, "--json"])
    return json.loads(output.getvalue()), code


def run_test(scratch: Path) -> None:
    ip("link", "set", "lo", "up")
    for transport in TRANSPORT_IPS[:2]:
        ip("address", "add", f"{transport}/32", "dev", "lo")
    ip("address", "add", f"{HOST_DNS_ADDRESS}/32", "dev", "lo")
    ip("address", "add", f"{IP_CHECK_ADDRESS}/32", "dev", "lo")
    Path("/etc/resolv.conf").write_text(f"nameserver {HOST_DNS_ADDRESS}\n", encoding="ascii")
    before = network_snapshot()
    ports = [free_port(), free_port()]
    while ports[0] == ports[1]:
        ports[1] = free_port()
    store = ProfileStore(config.RUNTIME_DIR / "profiles")
    store.directory.mkdir()
    with contextlib.ExitStack() as cleanup:
        host_api = start_child("peer", "host", str(scratch))
        cleanup.callback(cleanup_child, host_api)
        inners = []
        for index, profile in enumerate(PROFILES):
            store.add(profile, make_client(index), profile, str(ports[index]))
            (config.RUNTIME_DIR / f"{profile}.wanted").touch()
            resource = resource_name(profile)
            cleanup.callback(namespace.remove_namespace, resource)
            relay_dir = socks.RELAY_DIRECTORY / profile
            relay_dir.mkdir(mode=0o700)
            cleanup.callback(relay_dir.rmdir)
            cleanup.callback(socks.relay_socket(profile).unlink, missing_ok=True)
            peer = start_child("peer", profile, str(scratch), device=f"test-peer-{index}")
            cleanup.callback(cleanup_child, peer)
            inner = start_child("inner", profile, str(socks.RELAY_DIRECTORY), device=resource)
            cleanup.callback(cleanup_child, inner)
            inners.append(inner)
        hosts = []
        for index, profile in enumerate(PROFILES):
            host = start_child("host", profile, str(ports[index]), str(socks.RELAY_DIRECTORY))
            hosts.append(host)
            cleanup.callback(cleanup_child, host)
            wait_for_proxy(ports[index], host)
        for profile in PROFILES:
            report, code = run_cli(store, "ready", profile, "--unique")
            assert code == 0 and report["ready"], report
            assert report["uniqueness"] == "verified"
            assert report["dns_check"] == report["proxy_dns_check"] == "passed"
            expected = TEST_PUBLIC_IPS[profile]
            assert report["tunnel_public_ip"] == report["proxy_public_ip"] == expected
        report, code = run_cli(store, "status", "--host-ip")
        assert code == 0 and report["host_ip_check"]["public_ip"] == TEST_PUBLIC_IPS["host"], (
            report["host_ip_check"],
            code,
        )
        assert report["host_network_status"] == "unverified"
        occupied = start_child("host", PROFILES[0], str(ports[0]), str(socks.RELAY_DIRECTORY))
        cleanup.callback(cleanup_child, occupied)
        assert occupied.wait(timeout=5) != 0, "Proxy kedua berhasil mengambil port yang sama"
        for index, profile in enumerate(PROFILES):
            port, other = ports[index], 1 - index
            resource = resource_name(profile)
            assert_echo(port, profile)
            resolved = commands.run(
                [
                    "ip",
                    "netns",
                    "exec",
                    resource,
                    "getent",
                    "-s",
                    "dns",
                    "ahostsv4",
                    DNS_NAME.decode(),
                ]
            ).stdout.split()[0]
            assert resolved == PEER_ADDRESS.encode()
            assert_unavailable(partial(socket.create_connection, (TRANSPORT_IPS[index], port), 1))
            assert_unavailable(partial(connect, port, request=3))
            assert_unavailable(partial(connect, port, ipv6=True))
            with connect(port) as old:
                ip("-n", resource, "link", "set", resource, "down")
                assert socks.socks_responds(port), "Proxy mati bersama antarmuka"
                report, code = run_cli(store, "ready", profile)
                assert code == 1 and report["state"] == "blocked"
                assert_old_session_closed(old)
                assert_unavailable(partial(connect, port))
                assert_echo(ports[other], PROFILES[other])
                ip("-n", resource, "link", "set", resource, "up")
                # Linux removes the route when the interface is administratively down.
                ip("-n", resource, "-4", "route", "replace", "default", "dev", resource)
            assert_echo(port, profile)
            for session_count, sending in ((0, False), (1, False), (1, True), (6, True)):
                with contextlib.ExitStack() as clients:
                    sessions = [clients.enter_context(connect(port)) for _ in range(session_count)]
                    if sending:
                        for client in sessions:
                            client.sendall(b"traffic" * 4096)
                    assert_graceful_shutdown(hosts[index])
                    for client in sessions:
                        assert_peer_closed(client)
                report, code = run_cli(store, "ready", profile)
                assert code == 1 and "proxy_unavailable" in report["reasons"]
                assert report["tunnel_public_ip"] == TEST_PUBLIC_IPS[profile]
                assert_unavailable(partial(connect, port))
                assert_echo(ports[other], PROFILES[other])
                assert namespace.link_is_up(resource)
                hosts[index] = start_child("host", profile, str(port), str(socks.RELAY_DIRECTORY))
                cleanup.callback(cleanup_child, hosts[index])
                wait_for_proxy(port, hosts[index])
                assert_echo(port, profile)

            inner = inners[index]
            children_path = Path(f"/proc/{inner.pid}/task/{inner.pid}/children")
            microsocks_pids = children_path.read_text().split()
            assert len(microsocks_pids) == 1, "Proses anak microsocks belum ditemukan"
            with connect(port) as old, connect(port) as second:
                assert_graceful_shutdown(inner)
                assert_peer_closed(old)
                assert_peer_closed(second)
            assert all(not Path(f"/proc/{pid}").exists() for pid in microsocks_pids)
            assert not socks.relay_socket(profile).exists()
            assert_unavailable(partial(connect, port))
            assert_echo(ports[other], PROFILES[other])
            inners[index] = start_child(
                "inner", profile, str(socks.RELAY_DIRECTORY), device=resource
            )
            cleanup.callback(cleanup_child, inners[index])
            wait_for_proxy(port, hosts[index])
            assert_echo(port, profile)
        assert before == network_snapshot(), "Rute, DNS atau firewall ruang luar berubah"
    assert before == network_snapshot(), "Keadaan jaringan berubah setelah pembersihan"
    print(
        "Lulus: dua tunnel kernel, DNS, IP HTTPS dan kesiapan CLI, "
        "shutdown SIGTERM, putus terpisah, IPv6, UDP, serta loopback."
    )


def _wired_lab() -> None:
    ip("netns", "add", "underlay")
    ip("link", "add", "eth-lab", "type", "veth", "peer", "name", "isp-lab", "netns", "underlay")
    ip("link", "set", "lo", "up")
    ip("address", "add", "10.0.2.1/24", "dev", "eth-lab")
    ip("link", "set", "eth-lab", "up")
    ip("route", "add", "default", "via", "10.0.2.254")
    ip("-n", "underlay", "link", "set", "lo", "up")
    ip("-n", "underlay", "address", "add", "10.0.2.254/24", "dev", "isp-lab")
    ip("-n", "underlay", "link", "set", "isp-lab", "up")
    for address in (*TRANSPORT_IPS, HOST_DNS_ADDRESS, IP_CHECK_ADDRESS):
        ip("-n", "underlay", "address", "add", f"{address}/32", "dev", "lo")
    ip("-6", "address", "add", "fd42:1::1/64", "dev", "eth-lab", "nodad")
    ip("-n", "underlay", "-6", "address", "add", "fd42:1::2/64", "dev", "isp-lab", "nodad")
    ip("-n", "underlay", "-6", "address", "add", "2001:db8:2::2/128", "dev", "lo", "nodad")
    ip("-6", "route", "add", "default", "via", "fd42:1::2", "dev", "eth-lab")
    ip("netns", "add", "test-container")
    ip("link", "add", "docker0", "type", "bridge")
    ip("address", "add", "172.28.0.1/24", "dev", "docker0")
    ip("link", "set", "docker0", "up")
    ip("link", "add", "br-lab", "type", "veth", "peer", "name", "eth0", "netns", "test-container")
    ip("link", "set", "br-lab", "master", "docker0")
    ip("link", "set", "br-lab", "up")
    ip("-n", "test-container", "address", "add", "172.28.0.2/24", "dev", "eth0")
    ip("-n", "test-container", "link", "set", "eth0", "up")
    ip("-n", "test-container", "route", "add", "default", "via", "172.28.0.1")
    commands.run(["sysctl", "-qw", "net.ipv4.ip_forward=1"])
    commands.run(["sysctl", "-qw", "net.ipv4.conf.all.rp_filter=2"])
    ip("netns", "add", "test-tail")
    ip(
        "link",
        "add",
        "tailscale0",
        "type",
        "veth",
        "peer",
        "name",
        "tail-peer",
        "netns",
        "test-tail",
    )
    ip("link", "set", "tailscale0", "up")
    ip("address", "add", "100.64.10.1/32", "dev", "tailscale0", "noprefixroute")
    ip("route", "add", "100.64.10.2/32", "dev", "tailscale0", "table", "52")
    ip("-n", "test-tail", "link", "set", "tail-peer", "up")
    ip("-n", "test-tail", "address", "add", "100.64.10.2/32", "dev", "tail-peer")
    ip("-n", "test-tail", "route", "add", "100.64.10.1/32", "dev", "tail-peer")
    for family in ("-4", "-6"):
        tail_mark = ("fwmark", "0x80000/0xff0000")
        ip(family, "rule", "add", "pref", "5210", *tail_mark, "lookup", "main")
        ip(family, "rule", "add", "pref", "5230", *tail_mark, "lookup", "default")
        ip(family, "rule", "add", "pref", "5250", *tail_mark, "unreachable")
        ip(family, "rule", "add", "pref", "5270", "lookup", "52")
    commands.run(
        ["nft", "-f", "-"],
        data=b"""
table ip docker_lab {
    chain filtering {
        type filter hook forward priority filter; policy accept;
        ct state established,related accept
    }
    chain post {
        type nat hook postrouting priority srcnat;
        ip saddr 172.28.0.0/24 oifname != "docker0" masquerade
    }
}
""",
    )
    Path("/etc/resolv.conf").write_text(f"nameserver {HOST_DNS_ADDRESS}\n", encoding="ascii")


def _bridge_public_ip() -> str | None:
    reply = commands.run(
        [
            "ip",
            "netns",
            "exec",
            "test-container",
            "curl",
            "-q",
            "-fsS",
            "--noproxy",
            "*",
            "--max-time",
            "2",
            "--resolve",
            f"api.ipify.org:443:{IP_CHECK_ADDRESS}",
            "https://api.ipify.org/",
        ],
        check=False,
    )
    return reply.stdout.decode().strip() if reply.returncode == 0 else None


def _assert_path(expected: str, ports: list[int]) -> None:
    assert probes.host_public_ip() == TEST_PUBLIC_IPS[expected], expected
    assert _bridge_public_ip() == TEST_PUBLIC_IPS[expected], expected
    commands.run(["ping", "-c", "1", "-W", "1", "100.64.10.2"])
    for port, profile in zip(ports, PROFILES, strict=True):
        assert_echo(port, profile)


def _assert_guarded(ports: list[int]) -> None:
    assert _bridge_public_ip() is None, "Bridge traffic leaked to the underlay"
    assert_unavailable(partial(socket.create_connection, (IP_CHECK_ADDRESS, ECHO_PORT), 0.3))
    ipv6 = commands.run(["ping", "-6", "-c", "1", "-W", "1", "2001:db8:2::2"], check=False)
    assert ipv6.returncode != 0, "Internet IPv6 escaped the guard"
    commands.run(["ping", "-c", "1", "-W", "1", "100.64.10.2"])
    for port, profile in zip(ports, PROFILES, strict=True):
        assert_echo(port, profile)


def _public_admin_probe(store: ProfileStore) -> None:
    """Exercise reply rerouting in the kernel before the real SSH/XRDP VM checks."""
    public_ip, source, other = "198.51.100.1", "198.51.100.27", "198.51.100.28"
    for address in (public_ip, source, other):
        ip("-n", "underlay", "addr", "add", address + "/32", "dev", "lo")
    with socketserver.ThreadingTCPServer(("10.0.2.1", 0), Echo) as server:
        server.marker = b"admin"
        port = server.server_address[1]
        rules = f"""
        table ip admin_nat_lab {{
            chain outbound {{
                type nat hook output priority dstnat; policy accept;
                ip daddr {public_ip} tcp dport 38043 dnat to 10.0.2.1:{port}
            }}
        }}
        """
        commands.run(["ip", "netns", "exec", "underlay", "nft", "-f", "-"], data=rules.encode())
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def reachable(address: str) -> bool:
            probe = (
                "import socket, sys; "
                "s = socket.create_connection((sys.argv[1], 38043), 1, (sys.argv[2], 0)); "
                "s.sendall(b'probe'); assert s.recv(64) == b'admin:probe'"
            )
            result = commands.run(
                ["ip", "netns", "exec", "underlay", "python3", "-c", probe, public_ip, address],
                check=False,
            )
            if result.returncode:
                assert b"TimeoutError" in result.stderr, result.stderr.decode()
            return result.returncode == 0

        try:
            assert not reachable(source)
            with patch.object(main_network, "admin_listener", return_value=True):
                report, code = run_cli(
                    store,
                    "public-admin",
                    "enable",
                    "ssh",
                    "--apply",
                    "--port",
                    str(port),
                    "--local",
                    "10.0.2.1",
                    "--interface",
                    "eth-lab",
                    "--source",
                    source,
                )
            assert code == 0, report
            assert reachable(source), "Approved reply did not return through the physical route"
            assert not reachable(other), "Unapproved source reached the guest listener"
            assert recovery.restore_pending(report["transaction_id"])
            assert not reachable(source)
        finally:
            server.shutdown()
            thread.join(timeout=3)
            commands.run(
                ["ip", "netns", "exec", "underlay", "nft", "delete", "table", "ip", "admin_nat_lab"]
            )
            for address in (public_ip, source, other):
                ip("-n", "underlay", "addr", "del", address + "/32", "dev", "lo")
    print("PASS connection-marked admin replies through DNAT, source refusal and rollback.")


class PublicAccessLab:
    address = "198.51.100.61"
    clients = ("198.51.100.62", "198.51.100.63")
    guest = "10.0.2.1"
    outbound_port = 39001
    public_port = 48044

    def __init__(self, stack: contextlib.ExitStack):
        for address in (self.address, *self.clients):
            ip("-n", "underlay", "addr", "add", address + "/32", "dev", "lo")
        tcp = stack.enter_context(socketserver.ThreadingTCPServer((self.guest, 0), Echo))
        tcp.marker = b"public"
        self.port = tcp.server_address[1]
        udp = stack.enter_context(
            socketserver.ThreadingUDPServer((self.guest, self.port), PublicDatagram)
        )
        for server in (tcp, udp):
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            stack.callback(worker.join, 3)
            stack.callback(server.shutdown)
        self.nft(
            "underlay",
            f"""
            table ip public_access_lab {{
                chain nat_out {{
                    type nat hook output priority dstnat; policy accept;
                    ip daddr {self.address} tcp dport {self.public_port} dnat to {self.guest}:{self.port}
                    ip daddr {self.address} udp dport {self.public_port} dnat to {self.guest}:{self.port}
                }}
            }}
        """,
        )
        for device in ("underlay", "test-peer-2"):
            self.nft(
                device,
                f"""
                table ip public_access_count {{
                    counter tcp_probe {{}}
                    counter udp_probe {{}}
                    chain observe {{
                        type filter hook prerouting priority 110; policy accept;
                        ip daddr {self.clients[0]} tcp dport {self.outbound_port} counter name tcp_probe
                        ip daddr {self.clients[0]} udp dport {self.outbound_port} counter name udp_probe
                    }}
                }}
            """,
            )

    @staticmethod
    def nft(device: str, script: str) -> None:
        commands.run(["ip", "netns", "exec", device, "nft", "-f", "-"], data=script.encode())

    def replies(self, *, enabled: bool, clients: tuple[str, ...] = clients) -> None:
        probe = """
import socket, sys
address, port, client, protocol = sys.argv[1:]
kind = socket.SOCK_STREAM if protocol == "tcp" else socket.SOCK_DGRAM
with socket.socket(socket.AF_INET, kind) as connection:
    connection.settimeout(0.65)
    connection.bind((client, 0))
    try:
        connection.connect((address, int(port)))
        connection.sendall(b"probe")
        assert connection.recv(64) == b"public:probe"
    except TimeoutError:
        sys.exit(2)
"""
        for client in clients:
            for protocol in ("tcp", "udp"):
                result = commands.run(
                    [
                        "ip",
                        "netns",
                        "exec",
                        "underlay",
                        "python3",
                        "-c",
                        probe,
                        self.address,
                        str(self.public_port),
                        client,
                        protocol,
                    ],
                    check=False,
                )
                assert result.returncode == (0 if enabled else 2), (client, protocol, result)

    def outbound(self, *, expected_path: str | None) -> None:
        def counts() -> dict[str, tuple[int, ...]]:
            actual = {}
            for device in ("underlay", "test-peer-2"):
                output = ip(
                    "netns",
                    "exec",
                    device,
                    "nft",
                    "-j",
                    "list",
                    "table",
                    "ip",
                    "public_access_count",
                )
                actual[device] = tuple(
                    item["counter"]["packets"]
                    for item in json.loads(output)["nftables"]
                    if "counter" in item
                )
            return actual

        before = counts()
        target = (self.clients[0], self.outbound_port)
        with (
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection,
            contextlib.suppress(OSError),
        ):
            connection.sendto(b"new outbound", target)
        with contextlib.suppress(OSError), socket.create_connection(target, timeout=0.65):
            pass
        after = counts()
        for device, initial in before.items():
            assert all(
                (new > old if expected_path == device else new == old)
                for old, new in zip(initial, after[device], strict=True)
            ), (before, after, expected_path)

    def respects_firewall(self) -> None:
        commands.run(
            ["nft", "-f", "-"],
            data=f"""
            table inet user_public_lab {{
                chain incoming {{
                    type filter hook input priority 110; policy accept;
                    ip saddr {self.clients[1]} tcp dport {self.port} drop
                    ip saddr {self.clients[1]} udp dport {self.port} drop
                }}
            }}
        """.encode(),
        )
        try:
            self.replies(enabled=False, clients=(self.clients[1],))
            self.replies(enabled=True, clients=(self.clients[0],))
        finally:
            commands.run(["nft", "delete", "table", "inet", "user_public_lab"])


def _assert_app_namespace(store: ProfileStore) -> None:
    # Only desktop launch is simulated. DNS and HTTPS must cross the real veth.
    name = "vpd0123456789ab"
    with (
        patch.object(
            direct,
            "prepare",
            return_value=(name, 1000, HOST_DNS_ADDRESS, "eth0", direct.Desktop(())),
        ),
        patch.object(direct, "launch"),
        patch.object(systemd, "change_services"),
    ):
        report, code = run_cli(store, "exclude", "add", "app", "firefox")
        assert code == 0, report
        identifier = str(report["exclusions"][-1]["id"])
        report, code = run_cli(store, "exclude", "launch", identifier)
        assert code == 0, report
        # Emulate systemd's resolver mount with ip netns exec.
        (namespace.NETNS_CONFIG_DIR / name).symlink_to(config.RUNTIME_DIR / (name + ".dns"))
        address = probes.lookup_probe_host(name)
        assert address == IP_CHECK_ADDRESS
        assert probes.public_ip(namespace=name, address=address) == TEST_PUBLIC_IPS["host"]
        report, code = run_cli(store, "exclude", "remove", identifier)
        assert code == 0 and not namespace.resources_present(name), report


def _assert_installed_apps(store: ProfileStore) -> None:
    targets = ("lab-notes.desktop", "lab-viewer.desktop")
    applications = config.RUNTIME_DIR / "test-applications"
    applications.mkdir(exist_ok=True)
    for target in targets:
        (applications / target).write_text(
            "[Desktop Entry]\nType=Application\nName=VPN Lab\nExec=/usr/bin/true\n",
        )
    request = {"command": ["/usr/bin/true"], "session": {}, "environment": {}}
    with (
        patch.object(desktop_apps, "SYSTEM_APP_DIRS", (applications,)),
        patch.object(config, "owner_uid", return_value=1000),
        patch.object(direct, "desktop", return_value=direct.Desktop(())),
        patch.object(direct, "launch"),
        patch.object(direct, "_resolver", return_value=("eth0", HOST_DNS_ADDRESS)),
        patch.object(systemd, "service_state", return_value="inactive"),
    ):
        ids = []
        for target in targets:
            report = exclusions.execute(parse_arguments(["exclude", "add", "app", target]), store)
            ids.append(str(report["exclusions"][-1]["id"]))
            exclusions.execute(parse_arguments(["exclude", "open", target]), store, request)

        first, second = direct.installed_apps()
        assert direct.app_addresses(first)[1] != direct.app_addresses(second)[1]
        for name in (first, second):
            (namespace.NETNS_CONFIG_DIR / name).symlink_to(config.RUNTIME_DIR / (name + ".dns"))
            assert probes.lookup_probe_host(name) == IP_CHECK_ADDRESS
            assert (
                probes.public_ip(namespace=name, address=IP_CHECK_ADDRESS)
                == TEST_PUBLIC_IPS["host"]
            )
        peer = direct.app_addresses(second)[1]
        isolated = commands.run(
            ["ip", "netns", "exec", first, "ping", "-c", "1", "-W", "1", peer],
            check=False,
        )
        assert isolated.returncode == 1, "Direct apps can reach each other"
        ipv6 = commands.run(
            ["ip", "netns", "exec", second, "ping", "-6", "-c", "1", "-W", "1", "2001:db8:2::2"],
            check=False,
        )
        assert ipv6.returncode != 0, "Direct app has IPv6 egress"

        exclusions.execute(parse_arguments(["exclude", "disable", ids[0]]), store)
        assert not namespace.resources_present(first)
        assert tuple(direct.installed_apps()) == (second,)
        assert (
            probes.public_ip(namespace=second, address=IP_CHECK_ADDRESS) == TEST_PUBLIC_IPS["host"]
        )
        for identifier in ids:
            exclusions.execute(parse_arguments(["exclude", "remove", identifier]), store)
        assert not direct.installed_apps() and not namespace.resources_present(second)
        print("PASS two installed-app links, isolated DNS/IPv6, selective revocation and cleanup")


def _assert_direct(store: ProfileStore, ports: list[int], *, connected: bool) -> None:
    _assert_app_namespace(store)
    _assert_installed_apps(store)
    if connected:
        _assert_path(MAIN_PROFILE, ports)
    else:
        _assert_guarded(ports)
    kind, target = ("ip", IP_CHECK_ADDRESS) if connected else ("subnet", "93.184.215.0/24")
    report, code = run_cli(store, "exclude", "add", kind, target)
    assert code == 0, report
    rule = str(report["exclusions"][-1]["id"])
    result, code = run_cli(store, "confirm", report["transaction_id"])
    assert code == 0, result
    with socket.create_connection((IP_CHECK_ADDRESS, ECHO_PORT), timeout=2) as client:
        client.sendall(b"direct")
        assert receive_exact(client, 11) == b"host:direct"
        assert _bridge_public_ip() == (TEST_PUBLIC_IPS[MAIN_PROFILE] if connected else None)
        for port, profile in zip(ports, PROFILES, strict=True):
            with connect(port, literal=True) as proxy:
                proxy.sendall(b"isolated")
                expected = profile.encode() + b":isolated"
                assert receive_exact(proxy, len(expected)) == expected
        result, code = run_cli(store, "exclude", "remove", rule)
        assert code == 0, result
        assert_old_session_closed(client)


def _assert_profile_changes(store: ProfileStore, scratch: Path, ports: list[int]) -> None:
    """Drive the service boundaries with real WireGuard links and SOCKS5 subprocesses."""
    config.profile_confirmation_key(create=True)
    name = "rotate"
    resource = resource_name(name)
    port = free_port()
    managed = {name: port}
    children = {}
    peer_ip = {index: scratch / f"peer-{index}.ip" for index in (3, 4)}

    def stop_unit(unit):
        if child := children.pop(unit, None):
            cleanup_child(child)

    def stop_proxy():
        for unit in tuple(children):
            stop_unit(unit)

    def services(action, *units):
        for unit in units:
            if unit.endswith(".timer"):
                continue
            if "@" not in unit:
                raise AssertionError(f"Unexpected service operation {action} {unit}")
            target = unit.split("@")[1].removesuffix(".service")
            device = resource_name(target)
            if unit == connections.network_unit(target):
                if action == "start" and not namespace.namespace_exists(device):
                    connections.setup_network(store.get(target))
                elif action == "stop":
                    namespace.remove_namespace(device)
                continue
            host_unit, inner_unit = proxy.proxy_units(target)
            if action == "stop":
                stop_unit(unit)
                if unit == inner_unit:
                    socks.relay_socket(target).unlink(missing_ok=True)
            elif state(unit) != "active":
                if unit == host_unit:
                    assert proxy.permitted(target), "Public SOCKS5 start needs a permit"
                    services("start", inner_unit)
                    children[unit] = start_child(
                        "host", target, str(managed[target]), str(socks.RELAY_DIRECTORY)
                    )
                    wait_for_proxy(managed[target], children[unit])
                else:
                    assert unit == inner_unit
                    sock = socks.relay_socket(target)
                    sock.parent.mkdir(mode=0o700, exist_ok=True)
                    children[unit] = start_child(
                        "inner", target, str(socks.RELAY_DIRECTORY), device=device
                    )
                    deadline = time.monotonic() + 8
                    while not sock.exists():
                        if children[unit].poll() is not None or time.monotonic() >= deadline:
                            raise AssertionError("Private SOCKS5 relay did not start")
                        time.sleep(0.05)

    def state(unit):
        if unit.endswith(".timer"):
            return "active"
        target = unit.split("@")[1].removesuffix(".service")
        if unit == connections.network_unit(target):
            return "active" if namespace.namespace_exists(resource_name(target)) else "inactive"
        if target in PROFILES:
            return "active"
        child = children.get(unit)
        return "active" if child and child.poll() is None else "inactive"

    command = partial(run_cli, store, service_state=state)
    old = make_client(3, underlay="underlay", transport_ip=TRANSPORT_IPS[0]).replace(
        TRANSPORT_IPS[0].encode(), b"retry.vpn-manager.test"
    )
    new = make_client(4, underlay="underlay", transport_ip=TRANSPORT_IPS[1])
    previous = store.add(name, old, "Lab location", str(port))
    duplicate_ip.save_setting(name, False)
    host_unit, inner_unit = proxy.proxy_units(name)
    other_key = parse_wireguard(new)
    new_public = (
        commands.run(["wg", "pubkey"], data=(other_key.private_key + "\n").encode())
        .stdout.decode()
        .strip()
    )
    old_public = previous.key_id
    primary_link = main_guard.index(main_vpn.require().token)
    before = network_snapshot()

    def authorize(index, remove, allow):
        commands.run(
            [
                "ip",
                "netns",
                "exec",
                f"test-peer-{index}",
                "wg",
                "set",
                f"test-wg-{index}",
                "peer",
                remove,
                "remove",
                "peer",
                allow,
                "allowed-ips",
                f"{TUNNEL_ADDRESS}/32",
            ]
        )

    def apply_online(*args):
        preview, code = command(*args, "--dry-run")
        assert code == 0 and preview["reconnect"], preview
        return command(*args, "--apply", "--confirm", preview["confirmation"])

    with contextlib.ExitStack() as cleanup:
        cleanup.callback(store.delete, previous)
        cleanup.callback(namespace.remove_namespace, resource)
        cleanup.callback(stop_proxy)
        cleanup.enter_context(
            patch.object(cli, "_read_import", side_effect=lambda path: Path(path).read_bytes())
        )
        cleanup.enter_context(patch.object(systemd, "change_services", side_effect=services))
        cleanup.enter_context(
            patch.object(systemd, "stop_for_recovery", side_effect=partial(services, "stop"))
        )
        cleanup.enter_context(patch.object(systemd, "service_state", side_effect=state))
        cleanup.enter_context(patch.object(systemd, "configure_timer"))
        cleanup.enter_context(patch.object(systemd, "timer_enabled", return_value=True))
        cleanup.enter_context(patch.object(automatic, "ProfileStore", return_value=store))
        for index, marker in ((3, PROFILES[0]), (4, PROFILES[1])):
            peer = start_child(
                "peer", marker, str(scratch), str(peer_ip[index]), device=f"test-peer-{index}"
            )
            cleanup.callback(cleanup_child, peer)

        authorize(4, new_public, old_public)
        template = scratch / "location-template.conf"
        template.write_text(other_key.without_private_key(), encoding="ascii")
        result, code = command("change-location", name, str(template), "--apply")
        assert code == 0 and not result["reconnect"] and not namespace.namespace_exists(resource), (
            result
        )
        assert store.get(name).key_id == old_public
        assert template.read_text() == other_key.without_private_key()
        assert command("autostart", name, "on")[1] == 0
        (namespace.NETNS_CONFIG_DIR / resource).symlink_to(config.RUNTIME_DIR / (resource + ".dns"))
        automatic.tick(name)
        assert_echo(port, PROFILES[1])
        automatic.tick(name)
        retry = automatic._state(name)
        assert retry.mode == "profile" and proxy.requested(name)

        with connect(ports[1]) as neighbor:
            neighbor.sendall(b"before")
            assert receive_exact(neighbor, len(b"lab-b:before")) == b"lab-b:before"
            authorize(3, old_public, new_public)
            file = scratch / "location-with-key.conf"
            location = old.replace(
                previous.wireguard.private_key.encode(), other_key.private_key.encode()
            )
            file.write_bytes(location)
            args = ("change-location", name, str(file), "--use-file-key")
            preview, code = command(*args, "--dry-run")
            assert code == 0 and preview["reconnect"], preview
            inode = (namespace.NETNS_DIR / resource).stat().st_ino
            file.write_bytes(location.replace(f"DNS = {PEER_ADDRESS}".encode(), b"DNS = 10.23.0.3"))
            result, code = command(*args, "--apply", "--confirm", preview["confirmation"])
            assert code == 4 and "Run the preview again" in result["message"], result
            assert (namespace.NETNS_DIR / resource).stat().st_ino == inode
            assert_echo(port, PROFILES[1])

            file.write_bytes(location)
            result, code = command(*args, "--apply", "--confirm", preview["confirmation"])
            assert code == 0 and result["reconnect"], result
            assert_echo(port, PROFILES[0])
            changed = store.get(name)
            assert (
                changed.key_id == new_public
                and changed.port == port
                and changed.label == previous.label
            )

            inode = (namespace.NETNS_DIR / resource).stat().st_ino
            for key_name in (MAIN_PROFILE, PROFILES[1]):
                reply, code = command(
                    "change-key", name, key_name, "--apply", "--confirm", "0" * 16
                )
                assert code == 4 and key_name in reply["message"], reply
                assert (namespace.NETNS_DIR / resource).stat().st_ino == inode

            verify = admin._verify_replacement
            with patch.object(
                admin,
                "_verify_replacement",
                side_effect=lambda profile, required: (
                    profile.key_id == new_public and verify(profile, required)
                ),
            ):
                result, code = apply_online("change-key", name, "rotate")
            assert code == 1 and "Koneksi lama terverifikasi" in result["message"], result
            assert store.get(name) == changed and proxy.requested(name)
            assert_echo(port, PROFILES[0])

            authorize(3, new_public, old_public)
            result, code = apply_online("change-key", name, "rotate")
            assert code == 0 and result["reconnect"], result
            restored = store.get(name)
            assert (
                restored.key_id == old_public
                and restored.wireguard.endpoint_host == changed.wireguard.endpoint_host
            )
            assert restored.wireguard.peer_key == changed.wireguard.peer_key
            updated = automatic._state(name)
            assert updated.connected_at is not None
            assert replace(updated, connected_at=None) == replace(retry, connected_at=None)
            assert proxy.requested(name)
            setting, code = command("autostart", name, "status")
            assert code == 0 and setting["autostart_armed"] and setting["autostart"] == "profile", (
                setting
            )
            with patch.object(automatic, "monotonic", return_value=100) as clock:
                inode = (namespace.NETNS_DIR / resource).stat().st_ino
                old_inner, old_host = children[inner_unit], children[host_unit]
                old_host.kill()
                old_host.wait(timeout=3)
                automatic.tick(name)
                assert automatic._state(name).reason == automatic.Issue.PROXY
                clock.return_value = automatic._state(name).due
                automatic.tick(name)
                assert automatic._state(name) == replace(retry, connected_at=clock.return_value)
                assert (namespace.NETNS_DIR / resource).stat().st_ino == inode
                assert old_inner.poll() is not None and old_host.poll() is not None
                assert_echo(port, PROFILES[0])

                endpoint_file = config.STATE_DIR / (resource + ".endpoint.json")
                first = config.read_json(endpoint_file)["address"]
                assert first in TRANSPORT_IPS[:2]
                endpoint_port = restored.wireguard.endpoint_port
                filter_cmd = ["ip", "netns", "exec", "underlay", "nft"]
                blocked = commands.run(
                    [*filter_cmd, "-f", "-"],
                    check=False,
                    data=f"""
                        table inet retry_lab {{
                            chain input {{
                                type filter hook input priority filter; policy accept;
                                ip daddr {first} udp dport {endpoint_port} drop
                            }}
                        }}
                    """.encode(),
                )
                assert blocked.returncode == 0, blocked.stderr.decode()
                cleanup.callback(
                    commands.run, [*filter_cmd, "delete", "table", "inet", "retry_lab"], check=False
                )
                assert_unavailable(partial(connect, port, literal=True))
                assert_echo(ports[1], PROFILES[1])
                ip("-n", resource, "link", "set", resource, "down")
                assert_unavailable(partial(connect, port, literal=True))
                automatic.tick(name)
                assert automatic._state(name).reason == automatic.Issue.LINK
                clock.return_value = automatic._state(name).due
                automatic.tick(name)
                second = config.read_json(endpoint_file)["address"]
                assert {first, second} == set(TRANSPORT_IPS[:2])
                assert automatic._state(name) == replace(retry, connected_at=clock.return_value)
                assert store.get(name) == restored
                commands.run([*filter_cmd, "delete", "table", "inet", "retry_lab"])
            assert_echo(port, PROFILES[0])

            connected_at = automatic._state(name).connected_at
            with patch.object(automatic, "monotonic", return_value=connected_at) as clock:
                assert command("proxy", "stop", name)[1] == 0
                status, code = command("schedule", name, "30m")
                assert code == 0 and status["scheduled_reconnect"]["next_at"], status
                clock.return_value = connected_at + 1800
                with patch.object(connections, "start", wraps=connections.start) as start:
                    automatic.tick(name)
                    start.assert_called_once()
                status, code = command("schedule", name)
                scheduled = status["scheduled_reconnect"]
                assert code == 0 and scheduled["status"] == "scheduled", status
                assert (
                    scheduled["before_ip"] == scheduled["after_ip"] == TEST_PUBLIC_IPS[PROFILES[0]]
                )
                assert not proxy.requested(name) and not children
                assert_unavailable(partial(connect, port, literal=True))
                assert command("schedule", name, "off")[1] == 0
                assert command("proxy", "start", name)[1] == 0
                assert_echo(port, PROFILES[0])

            action = ("auto-resolve-duplicate-ip", name)
            relay_probe = probes.relay_public_ip

            def verify_closed(target):
                if target in managed:
                    assert_unavailable(partial(connect, managed[target], literal=True))
                return relay_probe(target)

            with connect(ports[0]) as older, connect(port) as legacy:
                # Emulate an active v1.3.0 profile coming across an install: the
                # listener exists, but the new policy and permit files do not.
                duplicate_ip.remove_setting(name)
                duplicate_ip.clear(name)
                proxy.revoke(name)
                legacy.sendall(b"before-monitor")
                assert (
                    receive_exact(legacy, len(b"lab-a:before-monitor")) == b"lab-a:before-monitor"
                )
                with (
                    patch.object(probes, "relay_public_ip", side_effect=verify_closed),
                    patch.object(automatic, "monotonic", return_value=100) as clock,
                    patch.object(duplicate_ip, "monotonic", side_effect=lambda: clock.return_value),
                    patch.object(connections, "start", wraps=connections.start) as start,
                ):
                    automatic.tick(name)
                    assert start.call_count == 3, (start.call_count, duplicate_ip.state(name))
                    assert_old_session_closed(legacy, must_close=True)
                    assert_unavailable(partial(connect, port, literal=True))
                    report, code = command(*action, "status")
                    resolution = report["auto_resolve_duplicate_ip"]
                    assert code == 0 and resolution["status"] == "blocked", report
                    assert resolution["attempts"] == 3 and resolution["next_retry"], report
                    due = duplicate_ip.state(name).due
                    assert due == 130
                    clock.return_value = due - 1
                    automatic.tick(name)
                    assert start.call_count == 3
                    clock.return_value = due
                    automatic.tick(name)
                    assert start.call_count == 4
                    assert_unavailable(partial(connect, port, literal=True))
                    peer_ip[3].write_text("8.8.8.9")
                    due = duplicate_ip.state(name).due
                    assert due == 190
                    clock.return_value = due
                    automatic.tick(name)
                    assert start.call_count == 4
                    assert duplicate_ip.state(name).status == "online"
                    assert_echo(port, PROFILES[0])

                    with connect(port) as session:
                        peer_ip[3].write_text(TEST_PUBLIC_IPS[PROFILES[0]])
                        clock.return_value += 21
                        automatic.tick(name)
                        assert_old_session_closed(session, must_close=True)
                        assert_unavailable(partial(connect, port, literal=True))
                        assert command(*action, "off")[1] == 0
                        assert_echo(port, PROFILES[0])

                older.sendall(b"after-duplicate")
                assert (
                    receive_exact(older, len(b"lab-a:after-duplicate")) == b"lab-a:after-duplicate"
                )
            neighbor.sendall(b"after")
            assert receive_exact(neighbor, len(b"lab-b:after")) == b"lab-b:after"
        _assert_path(MAIN_PROFILE, ports)
        assert main_guard.index(main_vpn.require().token) == primary_link
        assert network_snapshot() == before
        assert command("down", name)[1] == 0
        assert command("autostart", name, "off")[1] == 0

        authorize(4, old_public, new_public)
        peer_ip[3].write_text("8.8.8.9")
        peer_ip[4].write_text("8.8.8.9")
        older, later = "vpn10", "vpn2"
        for target, wireguard in ((older, old), (later, new)):
            managed[target] = free_port()
            store.add(target, wireguard, "", str(managed[target]))
            target_resource = resource_name(target)
            cleanup.callback(namespace.remove_namespace, target_resource)
            (namespace.NETNS_CONFIG_DIR / target_resource).symlink_to(
                config.RUNTIME_DIR / (target_resource + ".dns")
            )

        first_probe = threading.Event()
        second_started = threading.Event()

        def concurrent_up(target):
            if target == later:
                second_started.set()
            options = parse_arguments(["up", target, "--json"])
            return admin._profile_action("up", options)

        def concurrent_probe(target):
            if target == older and not first_probe.is_set():
                first_probe.set()
                assert second_started.wait(5)
            return verify_closed(target)

        with (
            patch.object(admin, "ProfileStore", return_value=store),
            patch.object(probes, "relay_public_ip", side_effect=concurrent_probe),
            ThreadPoolExecutor(max_workers=2) as workers,
        ):
            first_up = workers.submit(concurrent_up, older)
            assert first_probe.wait(8)
            second_up = workers.submit(concurrent_up, later)
            first, code = first_up.result()
            assert code == 0 and first["ready"], first
            second, code = second_up.result()
            assert code == 0 and not second["ready"], second

        assert_echo(managed[older], PROFILES[0])
        assert_unavailable(partial(connect, managed[later], literal=True))
        publish = proxy.publish

        def assert_off_transition(*args):
            published = []
            with connect(managed[older]) as conflicting, connect(ports[1]) as neighbor:

                def publish_after_hold(profile):
                    if profile.name == later:
                        assert_unavailable(partial(connect, managed[older], literal=True))
                        assert_old_session_closed(conflicting, must_close=True)
                        neighbor.sendall(b"r1")
                        assert receive_exact(neighbor, len(b"lab-b:r1")) == b"lab-b:r1"
                        published.append(profile.name)
                    publish(profile)

                with patch.object(proxy, "publish", side_effect=publish_after_hold):
                    if args:
                        reply, code = command(*args)
                        assert code == 0, reply
                    else:
                        with patch.object(
                            automatic, "monotonic", return_value=time.monotonic() + 1801
                        ):
                            automatic.tick(later)
                assert published == [later], published
                assert_echo(managed[later], PROFILES[1])

        assert_off_transition("auto-resolve-duplicate-ip", later, "off")
        for args in (("proxy", "start", later), ("restart", later), ("up", later)):
            if args[0] == "proxy":
                assert command("proxy", "stop", later)[1] == 0
            elif args[0] == "up":
                assert command("down", later)[1] == 0
            peer_ip[4].write_text("1.0.0.1")
            with patch.object(automatic, "monotonic", return_value=time.monotonic() + 21):
                automatic.tick(older)
            assert_echo(managed[older], PROFILES[0])
            peer_ip[4].write_text("8.8.8.9")
            assert_off_transition(*args)
        print("PASS F18 R1: On traffic is closed before publishing Off on all four manual paths.")

        peer_ip[4].write_text("1.0.0.1")
        with patch.object(automatic, "monotonic", return_value=time.monotonic() + 21):
            automatic.tick(older)
        assert_echo(managed[older], PROFILES[0])
        assert command("schedule", later, "30m")[1] == 0
        start_tunnel = connections.start

        def reconnect_with_duplicate(profile, **kwargs):
            if profile.name == later:
                peer_ip[4].write_text("8.8.8.9")
            start_tunnel(profile, **kwargs)

        with patch.object(connections, "start", side_effect=reconnect_with_duplicate):
            assert_off_transition()
        scheduled = automatic.schedule_status(later)["scheduled_reconnect"]
        assert scheduled["before_ip"] == "1.0.0.1" and scheduled["after_ip"] == "8.8.8.9", scheduled
        assert command("schedule", later, "off")[1] == 0
        print("PASS F18 R1: scheduled Off restart closed On before publish and kept neighbor live.")

        for target in (older, later):
            duplicate_ip.remove_setting(target)
            duplicate_ip.clear(target)
            proxy.revoke(target)
            (config.RUNTIME_DIR / (resource_name(target) + ".tunnel-start.json")).unlink()
        probing, resume = threading.Event(), threading.Event()

        def pause_probe(target):
            if target == older and not probing.is_set():
                probing.set()
                assert resume.wait(30)
            return verify_closed(target)

        with (
            patch.object(probes, "relay_public_ip", side_effect=pause_probe),
            patch.object(connections, "start", wraps=connections.start) as start,
            ThreadPoolExecutor(max_workers=1) as workers,
        ):
            monitor = workers.submit(automatic.tick, later)
            try:
                assert probing.wait(15)
                report, code = command("status")
                assert code == 0, report
                rows = {row["profile"]: row for row in report["profiles"]}
                assert not rows[older]["ready"] and not rows[later]["ready"]
                assert_unavailable(partial(connect, managed[older], literal=True))
                assert_echo(ports[1], PROFILES[1])
                start.assert_not_called()
            finally:
                resume.set()
            monitor.result()
            assert start.call_count == 3
            assert all(call.args[0].name == older for call in start.call_args_list)
        print("PASS #46: JSON status and neighbor SOCKS5 passed during a paused relay probe.")
        assert_unavailable(partial(connect, managed[older], literal=True))
        assert_unavailable(partial(connect, managed[later], literal=True))
        assert command("down", older)[1] == 0
        automatic.tick(older)
        assert not connections.requested(older)
        with patch.object(automatic, "monotonic", return_value=time.monotonic() + 21):
            automatic.tick(later)
        assert_echo(managed[later], PROFILES[1])
        assert command("down", later)[1] == 0
    print(
        "PASS Location/key replacement, rollback, SOCKS5, autostart, reconnect and neighboring tunnels."
    )
    print("PASS Proxy-only recovery and alternate DNS endpoint with no underlay fallback.")
    print("PASS Scheduled profile restart preserves a stopped proxy and neighboring sessions.")
    print(
        "PASS F18: private probes precede SOCKS5 traffic, concurrent Connects are serialized, "
        "legacy order falls back to profile number, live sessions close on conflict, "
        "retries continue after three, and Off/Disconnect preserve neighboring sessions."
    )


def run_main_test(scratch: Path) -> None:
    _wired_lab()
    store = ProfileStore(config.RUNTIME_DIR / "main-profiles")
    store.directory.mkdir()
    helper = main_guard.run
    probe_helper = probes.run
    host_links = main_network.host_links
    activation_ips = {name: scratch / f"activation-{name}.ip" for name in (*PROFILES, MAIN_PROFILE)}

    def simulated_tailscale():
        links = host_links()
        return {**links, "tailscale0": "tun"}

    def simulated_dns_query(args, **kwargs):
        if args[0] != "resolvectl":
            return probe_helper(args, **kwargs)
        assert args[-2:] == ["query", probes.IP_CHECK_HOST]
        assert "--cache=no" in args and f"--interface={main_guard.DEVICE}" in args
        reply = probe_helper(["getent", "-s", "dns", "ahostsv4", args[-1]], **kwargs)
        if reply.returncode == 0:
            reply.stdout = b"api.ipify.org IN A " + reply.stdout.split()[0] + b"\n"
        return reply

    def simulated_resolved(args, **kwargs):
        if args[0] == "resolvectl":
            if args[1] == "dns":
                Path("/etc/resolv.conf").write_text(f"nameserver {args[3]}\n", encoding="ascii")
            return None
        if args[0] == "ip":
            result = helper(args, check=False, **kwargs)
            if result.returncode:
                print(
                    f"Lab routing command {args!r}: {result.stderr.decode(errors='replace')}",
                    file=sys.stderr,
                )
                raise VpnError("Lab routing command failed")
        else:
            result = helper(args, **kwargs)
        if args == ["ip", "link", "delete", "dev", main_guard.DEVICE]:
            Path("/etc/resolv.conf").write_text(
                f"nameserver {HOST_DNS_ADDRESS}\n", encoding="ascii"
            )
        return result

    with contextlib.ExitStack() as stack:
        stack.enter_context(patch.object(config, "PROFILES_DIR", store.directory))
        for target, stub in (
            (systemd, "arm_recovery_timer"),
            (systemd, "cancel_recovery_timer"),
            (systemd, "require_main_boot_guard"),
            (systemd, "queue_main_lan"),
            (systemd, "change_services"),
        ):
            stack.enter_context(patch.object(target, stub))
        stack.enter_context(patch.object(main_network, "LEGACY_TABLES", (scratch / "legacy",)))
        stack.enter_context(
            patch.object(main_network, "host_links", side_effect=simulated_tailscale)
        )
        stack.enter_context(
            patch.object(
                main_network,
                "nftables_service_state",
                return_value="compatible",
            )
        )
        stack.enter_context(patch.object(main_vpn.main_preview, "require_resolved_stub"))
        stack.enter_context(patch.object(main_guard, "run", side_effect=simulated_resolved))
        stack.enter_context(patch.object(probes, "run", side_effect=simulated_dns_query))
        ports = []
        listeners = {}
        for index, profile in enumerate((*PROFILES, MAIN_PROFILE)):
            data = make_client(index, underlay="underlay")
            port = None
            if profile == MAIN_PROFILE:
                data = data.replace(TRANSPORT_IPS[index].encode(), b"bootstrap.example")
            else:
                port = free_port()
                duplicate_ip.record_start(profile)
            store.add(profile, data, "", str(port) if port is not None else None)
            peer = start_child(
                "peer",
                profile,
                str(scratch),
                str(activation_ips[profile]),
                device=f"test-peer-{index}",
            )
            stack.callback(cleanup_child, peer)
            if port is not None:
                ports.append(port)
                relay = socks.RELAY_DIRECTORY / profile
                relay.mkdir(mode=0o700, exist_ok=True)
                stack.callback(namespace.remove_namespace, resource_name(profile))
                inner = start_child(
                    "inner", profile, str(socks.RELAY_DIRECTORY), device=resource_name(profile)
                )
                host = start_child("host", profile, str(port), str(socks.RELAY_DIRECTORY))
                listeners[profile] = host
                stack.callback(cleanup_child, inner)
                stack.callback(cleanup_child, host)
                wait_for_proxy(port, host)
        physical = start_child("peer", "host", str(scratch), device="underlay")
        stack.callback(cleanup_child, physical)
        deadline = time.monotonic() + 5
        while True:
            try:
                with socket.create_connection((IP_CHECK_ADDRESS, ECHO_PORT), timeout=0.3):
                    break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.1)
        while ip("-6", "address", "show", "tentative"):
            if time.monotonic() >= deadline:
                raise AssertionError("IPv6 duplicate address detection did not finish")
            time.sleep(0.1)
        commands.run(["ping", "-6", "-c", "1", "-W", "1", "2001:db8:2::2"])
        settings = config.STATE_DIR / "settings.json"
        stack.enter_context(patch.object(config, "SETTINGS_FILE", settings))
        config.write_json(settings, {"owner_uid": 1000, "public_access": "automatic"})
        public = PublicAccessLab(stack)
        public.replies(enabled=True)
        public.outbound(expected_path="underlay")
        before = network_snapshot()
        _assert_path("host", ports)
        isolated = store.get(PROFILES[0])
        conflicting_main = store.add(
            "shared",
            isolated.wireguard.source.encode(),
            "",
            None,
            stored_key=isolated.name,
        )
        report, code = run_cli(store, "main", conflicting_main.name, "--apply")
        assert code == 4 and isolated.name in report["message"], report
        assert main_vpn.current() is None and network_snapshot() == before
        assert namespace.link_is_up(resource_name(isolated.name))
        store.delete(conflicting_main)
        with socket.create_connection((IP_CHECK_ADDRESS, ECHO_PORT), timeout=1) as old_physical:
            old_physical.sendall(b"baseline")
            assert old_physical.recv(64) == b"host:baseline"
            report, code = run_cli(store, "main", MAIN_PROFILE, "--apply")
            assert code == 0, report
            txn = report["transaction_id"]
            assert report["main_vpn"]["protection"] == "active"
            assert report["schema_version"] == 1 and report["main_vpn"]["kill_switch"] == "off"
            assert "original public IP" in report["warning"]
            assert report["main_vpn"]["public_access"] == "automatic"
            primary = store.get(MAIN_PROFILE)
            shared = store.add(
                "shared", primary.wireguard.source.encode(), "", None, stored_key=MAIN_PROFILE
            )
            try:
                connections.setup_network(shared)
            except BusyError as error:
                assert MAIN_PROFILE in str(error)
            else:
                raise AssertionError("An isolated tunnel reused the active main VPN key")
            assert not namespace.resources_present(resource_name(shared.name))
            store.delete(shared)
            public.replies(enabled=True)
            public.outbound(expected_path="test-peer-2")
            public.respects_firewall()
            _assert_path(MAIN_PROFILE, ports)
            assert_old_session_closed(old_physical)
            report, code = run_cli(store, "status", "--host-ip")
            assert code == 0 and report["host_ip_check"]["state"] == "verified", report
            assert report["host_ip_check"]["public_ip"] == TEST_PUBLIC_IPS[MAIN_PROFILE]
            # Tighten a bridge rule without changing the count, then roll back normally.
            entries = main_network.nft_objects(["list", "table", "inet", main_guard.TABLE])
            handle = next(
                item["rule"]["handle"]
                for item in entries
                if item.get("rule", {}).get("chain") == "bridge_forward"
            )
            commands.run(
                [
                    "nft",
                    "replace",
                    "rule",
                    "inet",
                    main_guard.TABLE,
                    "bridge_forward",
                    "handle",
                    str(handle),
                    "drop",
                ]
            )
            report, code = run_cli(store, "ready", MAIN_PROFILE)
            assert code == 1 and not report["ready"] and not report["route_protected"], report
        assert recovery.restore_pending(txn)
        after = network_snapshot()
        assert after == before, [(old, new) for old, new in zip(before, after) if old != new]
        _assert_path("host", ports)
        report, code = run_cli(store, "main", MAIN_PROFILE, "--apply")
        assert code == 0, report
        _, code = run_cli(store, "confirm", report["transaction_id"])
        assert code == 0
        switch, code = run_cli(store, "kill-switch", MAIN_PROFILE, "status")
        assert code == 0 and switch["main_vpn"]["kill_switch"] == "off", switch
        print("PASS First activation persists Kill Switch Off while the main tunnel is protected.")
        assert run_cli(store, "kill-switch", MAIN_PROFILE, "on")[1] == 0
        _assert_profile_changes(store, scratch, ports)
        report, code = run_cli(store, "public-access", "set", "disabled", "--dry-run")
        assert code == 0 and report["dry_run"] and report["schema_version"] == 1, report
        public.replies(enabled=True)
        report, code = run_cli(store, "public-access", "set", "disabled", "--apply")
        assert code == 0, report
        public.replies(enabled=False)
        assert recovery.restore_pending(report["transaction_id"])
        public.replies(enabled=True)
        report, code = run_cli(store, "public-access", "set", "restricted", "--apply")
        assert code == 0, report
        assert run_cli(store, "confirm", report["transaction_id"])[1] == 0
        _public_admin_probe(store)
        report, code = run_cli(store, "public-access", "set", "automatic", "--apply")
        assert code == 0, report
        assert run_cli(store, "confirm", report["transaction_id"])[1] == 0
        _assert_direct(store, ports, connected=True)
        _assert_path(MAIN_PROFILE, ports)
        with socket.create_connection((IP_CHECK_ADDRESS, ECHO_PORT), timeout=1) as old:
            old.sendall(b"main")
            assert old.recv(64) == b"primary:main"
            ip("-n", "test-peer-2", "link", "set", "test-wg-2", "down")
            _assert_guarded(ports)
            public.replies(enabled=True)
            public.outbound(expected_path=None)
            assert_old_session_closed(old)
        saved = main_vpn.require()
        ip("link", "set", main_guard.DEVICE, "down")
        with (
            patch.object(automatic, "ProfileStore", return_value=store),
            patch.object(automatic, "monotonic", return_value=200) as clock,
            patch.object(main_guard, "release", side_effect=AssertionError("Guard released")),
        ):
            automatic.tick(MAIN_PROFILE)
            retry = automatic._state(MAIN_PROFILE)
            assert retry.attempts == 1 and retry.due == 240
            assert main_vpn.require() == saved
            assert main_vpn.status(check_ip=False)["protection"] == "active"
            _assert_guarded(ports)
            _assert_direct(store, ports, connected=False)
            public.replies(enabled=True)
            public.outbound(expected_path=None)
            ip("-n", "test-peer-2", "link", "set", "test-wg-2", "up")
            ip("-n", "test-peer-2", "route", "replace", f"{TUNNEL_ADDRESS}/32", "dev", "test-wg-2")
            clock.return_value = retry.due
            automatic.tick(MAIN_PROFILE)
            assert automatic._state(MAIN_PROFILE) == automatic.Retry(
                "main", connected_at=clock.return_value
            )
            assert main_vpn.require() == saved
            assert main_vpn.status()["connection"] == "verified"
        public.replies(enabled=True)
        public.outbound(expected_path="test-peer-2")
        _assert_path(MAIN_PROFILE, ports)
        _assert_main_controls(store, scratch, stack, ports, public)
        report, code = run_cli(store, "recovery", "release", "--allow-direct")
        assert code == 0 and report["main_vpn"]["protection"] == "released", report
        _assert_path("host", ports)
        _assert_initial_main_duplicate(store, stack, ports, listeners, activation_ips, public)
        assert network_snapshot() == before, "Release left changed routing, DNS or firewall"
    print(
        "Passed: host, bridge, IPv6 guard, hostname, mesh routing, two SOCKS5 proxies and recovery."
    )
    print(
        "PASS Automatic TCP/UDP DNAT, both clients, user firewall, outbound direction, reconnect and rollback."
    )
    print(
        "PASS Shared client key blocked between the main VPN and isolated profiles in both directions."
    )
    print("PASS Main VPN automatic recovery retained the saved endpoint and kill switch.")


def _assert_initial_main_duplicate(store, stack, ports, listeners, activation_ips, public) -> None:
    target, neighbor = PROFILES
    profile = store.get(target)
    host_unit, _ = proxy.proxy_units(target)

    def state(unit):
        if unit.startswith("vpn-manager@"):
            name = unit.split("@")[1].removesuffix(".service")
            return "active" if namespace.namespace_exists(resource_name(name)) else "inactive"
        if unit == host_unit and listeners[target].poll() is not None:
            return "inactive"
        return "active"

    def services(action, *units):
        if host_unit not in units:
            return
        if action == "stop":
            cleanup_child(listeners[target])
        elif listeners[target].poll() is not None:
            assert proxy.permitted(target)
            host = start_child("host", target, str(ports[0]), str(socks.RELAY_DIRECTORY))
            listeners[target] = host
            stack.callback(cleanup_child, host)
            wait_for_proxy(ports[0], host)

    command = partial(run_cli, store, service_state=state)
    with (
        patch.object(systemd, "change_services", side_effect=services),
        patch.object(systemd, "stop_for_recovery", side_effect=partial(services, "stop")),
        patch.object(systemd, "service_state", side_effect=state),
        connect(ports[1]) as untouched,
    ):
        automatic.begin(profile, "profile")
        connections._wanted_file(target).touch()
        proxy.record_request(profile)
        proxy.publish(profile)
        neighbor_profile = store.get(neighbor)
        connections._wanted_file(neighbor).touch()
        proxy.record_request(neighbor_profile)
        proxy.publish(neighbor_profile)
        for confirm in (True, False):
            address = TEST_PUBLIC_IPS[target]
            activation_ips[MAIN_PROFILE].write_text(address)
            activation_ips[target].write_text(address)
            with connect(ports[0]) as conflicting:
                reply, code = command("main", MAIN_PROFILE, "--apply")
                assert code == 0 and reply["transaction_state"] == "pending", reply
                assert reply["main_vpn"]["public_ip"] == address, reply
                assert_old_session_closed(conflicting, must_close=True)
                assert_unavailable(partial(connect, ports[0], literal=True))
                public.replies(enabled=True)
                report, code = command("auto-resolve-duplicate-ip", target, "status")
                resolution = report["auto_resolve_duplicate_ip"]
                assert code == 0 and resolution["status"] == "blocked", report
                assert resolution["duplicates"] == [MAIN_PROFILE], report

            txn = reply["transaction_id"]
            if confirm:
                assert command("confirm", txn)[1] == 0
                activation_ips[target].write_text("8.8.8.9")
            else:
                assert recovery.restore_pending(txn)
            next_check = max(time.monotonic(), duplicate_ip.next_check())
            with patch.object(automatic, "monotonic", return_value=next_check):
                automatic.tick(target)
            resolution = duplicate_ip.state(target)
            assert resolution.status == "online", (confirm, resolution)
            assert_echo(ports[0], target)
            untouched.sendall(b"r2")
            assert receive_exact(untouched, len(b"lab-b:r2")) == neighbor.encode() + b":r2"
            if confirm:
                assert command("recovery", "release", "--allow-direct")[1] == 0
    print(
        "PASS F18 R2: activation closes the conflicting SOCKS5 before returning, "
        "and the monitor restores it after confirm or timed rollback."
    )


def _assert_main_controls(store, scratch, stack, ports, public) -> None:
    command = partial(run_cli, store)
    original = store.get(MAIN_PROFILE)
    proxies = [store.get(name) for name in PROFILES]
    saved = main_vpn.require()
    neighbor = stack.enter_context(connect(ports[1]))
    stack.enter_context(
        patch.object(cli, "_read_import", side_effect=lambda path: Path(path).read_bytes())
    )
    alt = make_client(5, underlay="underlay", transport_ip=TRANSPORT_IPS[1]).replace(
        TRANSPORT_IPS[1].encode(), b"backup.vpn-manager.test"
    )
    stack.callback(
        cleanup_child, start_child("peer", "primary-alt", str(scratch), device="test-peer-5")
    )
    alt_file, original_file = scratch / "alt.conf", scratch / "original.conf"
    alt_file.write_bytes(alt)
    original_file.write_bytes(original.wireguard.without_private_key().encode())

    def change(*args, code=0):
        preview, actual = command(*args, "--dry-run")
        assert actual == 0, preview
        reply, actual = command(*args, "--apply", "--confirm", preview["confirmation"])
        assert actual == code, reply
        return reply

    report, code = command("down", MAIN_PROFILE)
    assert code == 0 and report["main_vpn"]["protection"] == "default", report
    assert main_vpn.require().token == saved.token
    _assert_path("host", ports)
    commands.run(["ping", "-6", "-c", "1", "-W", "1", "2001:db8:2::2"])
    public.replies(enabled=True)
    public.outbound(expected_path="underlay")
    _assert_installed_apps(store)
    status, code = command("status", "--host-ip")
    assert code == 0 and status["host_ip_check"]["public_ip"] == TEST_PUBLIC_IPS["host"]
    assert command("down", MAIN_PROFILE)[1] == 0

    args = ("change-location", MAIN_PROFILE, str(alt_file), "--use-file-key")
    assert not change(*args)["reconnect"]
    original_key = store.keys.get(original.key_id).name
    alt_key = store.keys.get(store.get(MAIN_PROFILE).key_id).name
    assert not change("change-key", MAIN_PROFILE, original_key)["reconnect"]
    assert not change("change-key", MAIN_PROFILE, alt_key)["reconnect"]
    assert main_guard.index(saved.token) is None
    assert main_vpn.require().endpoint == TRANSPORT_IPS[1]
    assert alt_file.read_bytes() == alt
    assert command("up", MAIN_PROFILE)[1] == 0
    _assert_path("primary-alt", ports)

    alternate = store.get(MAIN_PROFILE)
    failure = change("change-key", MAIN_PROFILE, original_key, code=1)
    current = store.get(MAIN_PROFILE)
    assert current == alternate, (
        failure,
        current.key_id == alternate.key_id,
        main_vpn.require().endpoint,
        recovery._journal().exists(),
    )
    _assert_path("primary-alt", ports)
    for profile in PROFILES:
        reply, code = command("change-key", MAIN_PROFILE, profile, "--dry-run")
        assert code == 4 and profile in reply["message"]

    commands.run(
        [
            "ip",
            "netns",
            "exec",
            "test-peer-5",
            "wg",
            "set",
            "test-wg-5",
            "peer",
            alternate.key_id,
            "remove",
            "peer",
            original.key_id,
            "allowed-ips",
            f"{TUNNEL_ADDRESS}/32",
        ]
    )
    assert change("change-key", MAIN_PROFILE, original_key)["reconnect"]
    assert store.get(MAIN_PROFILE).key_id == original.key_id
    _assert_path("primary-alt", ports)

    reply = change("change-location", MAIN_PROFILE, str(original_file), "--key", original_key)
    assert reply["reconnect"]
    assert store.get(MAIN_PROFILE) == original
    _assert_path(MAIN_PROFILE, ports)
    assert command("restart", MAIN_PROFILE)[1] == 0

    assert command("kill-switch", MAIN_PROFILE, "off")[1] == 2
    assert command("kill-switch", MAIN_PROFILE, "off", "--allow-direct")[1] == 0
    _assert_path(MAIN_PROFILE, ports)
    use_profile = main_vpn._use_profile

    def use_profile_guarded(state, profile):
        _assert_guarded(ports)
        use_profile(state, profile)

    connected_at = automatic._state(MAIN_PROFILE).connected_at
    with (
        patch.object(automatic, "ProfileStore", return_value=store),
        patch.object(automatic, "monotonic", return_value=connected_at) as clock,
        patch.object(main_vpn, "_use_profile", side_effect=use_profile_guarded) as restart,
    ):
        status, code = command("schedule", MAIN_PROFILE, "30m")
        assert code == 0 and status["scheduled_reconnect"]["next_at"], status
        clock.return_value = connected_at + 1799
        automatic.tick(MAIN_PROFILE)
        restart.assert_not_called()
        clock.return_value = connected_at + 1800
        automatic.tick(MAIN_PROFILE)
        restart.assert_called_once()
        status, code = command("schedule", MAIN_PROFILE, "status")
        scheduled = status["scheduled_reconnect"]
        assert code == 0 and scheduled["status"] == "scheduled", status
        assert scheduled["before_ip"] == scheduled["after_ip"] == TEST_PUBLIC_IPS[MAIN_PROFILE]
        assert command("schedule", MAIN_PROFILE, "off")[1] == 0
    _assert_path(MAIN_PROFILE, ports)
    print("PASS Scheduled Main VPN restart retained protection with Kill Switch Off.")

    ip("-n", "test-peer-2", "link", "set", "test-wg-2", "down")
    ip("link", "set", main_guard.DEVICE, "down")
    with (
        patch.object(automatic, "ProfileStore", return_value=store),
        patch.object(automatic, "monotonic", return_value=200) as clock,
    ):
        automatic.tick(MAIN_PROFILE)
        retry = automatic._state(MAIN_PROFILE)
        assert retry.attempts == 1 and retry.due == 240
        assert main_vpn.status(check_ip=False)["protection"] == "default"
        _assert_path("host", ports)
        public.outbound(expected_path="underlay")
        ip("-n", "test-peer-2", "link", "set", "test-wg-2", "up")
        ip("-n", "test-peer-2", "route", "replace", f"{TUNNEL_ADDRESS}/32", "dev", "test-wg-2")
        clock.return_value = retry.due
        automatic.tick(MAIN_PROFILE)
        recovered = automatic._state(MAIN_PROFILE)
        assert recovered.mode == "main" and not (
            recovered.attempts or recovered.reason or recovered.due
        )
    _assert_path(MAIN_PROFILE, ports)
    assert command("kill-switch", MAIN_PROFILE, "on")[1] == 0
    assert command("down", MAIN_PROFILE)[1] == 0
    assert [store.get(name) for name in PROFILES] == proxies
    neighbor.sendall(b"after")
    assert receive_exact(neighbor, len(b"lab-b:after")) == b"lab-b:after"
    print("PASS Main VPN controls, alternate server, failed key rollback and SOCKS5 isolation.")


def main() -> None:
    role, *arguments = sys.argv[1:]
    if role == "peer":
        serve_peer(
            arguments[0], Path(arguments[1]), Path(arguments[2]) if len(arguments) > 2 else None
        )
        return
    if role in {"inner", "host"}:
        socks.RELAY_DIRECTORY = Path(arguments[-1])
        commands.SYSTEM_PATH = os.environ["PATH"]
        commands.SYSTEM_ENV["PATH"] = commands.SYSTEM_PATH
        try:
            if role == "host":
                server = socks.serve_host(arguments[0], int(arguments[1]))
                asyncio.run(socks.run_until_stopped(server))
            else:
                asyncio.run(socks.run_until_stopped(socks.serve_namespace(arguments[0])))
        except VpnError as error:
            raise SystemExit(str(error)) from None
        return
    tools_path = arguments[0]
    commands.SYSTEM_PATH = tools_path + ":" + commands.SYSTEM_PATH
    commands.SYSTEM_ENV["PATH"] = commands.SYSTEM_PATH
    os.environ["PATH"] = commands.SYSTEM_PATH
    config.RUNTIME_DIR.mkdir(mode=0o700)
    socks.RELAY_DIRECTORY.mkdir()
    scratch = Path(role)
    config.STATE_DIR = scratch / "vpn-state"
    config.STATE_DIR.mkdir(mode=0o700)
    if arguments[1:] == ["main"]:
        run_main_test(scratch)
    else:
        run_test(scratch)


if __name__ == "__main__":
    main()
