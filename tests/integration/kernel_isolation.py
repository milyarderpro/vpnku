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
from functools import partial
from pathlib import Path
from unittest.mock import patch

from vpn_manager import admin, cli, config
from vpn_manager.errors import VpnError
from vpn_manager.linux import commands, namespace, probes, socks
from vpn_manager.services.profiles import ProfileStore, resource_name
from vpn_manager.wg_config import parse_wireguard

TUNNEL_ADDRESS = "10.23.0.2"
PEER_ADDRESS = "10.23.0.1"
ECHO_PORT = 17070
IP_CHECK_ADDRESS = "93.184.215.14"
HOST_DNS_ADDRESS = "192.0.2.53"
TEST_PUBLIC_IPS = {"lab-a": "8.8.8.8", "lab-b": "1.1.1.1", "host": "9.9.9.9"}
DNS_NAME = b"echo.vpn-manager.test"
PROFILES = ("lab-a", "lab-b")
TRANSPORT_IPS = ("192.0.2.10", "192.0.2.11")


class Resolver(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        query, connection = self.request
        end = query.index(b"\0", 12) + 1
        question = query[12:end + 4]
        kind = struct.unpack("!H", query[end:end + 2])[0]
        answer = b""
        if kind == 1:
            answer = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 0, 4)
            address = IP_CHECK_ADDRESS if b"ipify" in question else PEER_ADDRESS
            answer += socket.inet_aton(address)
        response = query[:2] + struct.pack("!HHHHH", 0x8180, 1, bool(answer), 0, 0)
        connection.sendto(response + question + answer, self.client_address)


class Echo(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        with contextlib.suppress(ConnectionError):
            while data := self.request.recv(4096):
                self.request.sendall(self.server.marker + b":" + data)


class PublicIPServer(http.server.ThreadingHTTPServer):
    def server_bind(self) -> None:
        # The fixture starts its DNS server after binding the HTTPS listener.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class PublicIP(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = TEST_PUBLIC_IPS[self.server.marker].encode() + b"\n"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_values) -> None:
        return


def serve_peer(marker: str, scratch: Path) -> None:
    resolver_address = HOST_DNS_ADDRESS if marker == "host" else PEER_ADDRESS
    with (
        socketserver.UDPServer((resolver_address, 53), Resolver) as resolver,
        PublicIPServer((IP_CHECK_ADDRESS, 443), PublicIP) as api,
        socketserver.ThreadingTCPServer((resolver_address, ECHO_PORT), Echo) as echo,
    ):
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(scratch / "certificate.pem", scratch / "key.pem")
        api.socket = tls.wrap_socket(api.socket, server_side=True)
        api.marker = marker
        echo.daemon_threads = True
        echo.marker = marker.encode()
        threads = [threading.Thread(target=server.serve_forever, daemon=True)
                   for server in (resolver, api)]
        for thread in threads:
            thread.start()
        try:
            echo.serve_forever()
        finally:
            resolver.shutdown()
            api.shutdown()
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


def make_client(index: int) -> bytes:
    peer = f"test-peer-{index}"
    device = f"test-wg-{index}"
    endpoint_port = 52101 + index
    keys = [commands.run(["wg", "genkey"]).stdout.strip() for _ in range(2)]
    public = [commands.run(["wg", "pubkey"], data=key + b"\n").stdout.strip() for key in keys]
    ip("netns", "add", peer)
    ip("link", "add", "name", device, "type", "wireguard")
    ip("link", "set", "dev", device, "netns", peer)
    config_data = (
        b"[Interface]\nPrivateKey = " + keys[0]
        + f"\nListenPort = {endpoint_port}\n[Peer]\nPublicKey = ".encode()
        + public[1] + f"\nAllowedIPs = {TUNNEL_ADDRESS}/32\n".encode()
    )
    commands.run(["ip", "netns", "exec", peer, "wg", "setconf", device, "/dev/stdin"],
                 data=config_data)
    ip("-n", peer, "link", "set", "lo", "up")
    ip("-n", peer, "address", "add", f"{IP_CHECK_ADDRESS}/32", "dev", "lo")
    ip("-n", peer, "address", "add", f"{PEER_ADDRESS}/32", "dev", device)
    ip("-n", peer, "link", "set", device, "up")
    ip("-n", peer, "route", "add", f"{TUNNEL_ADDRESS}/32", "dev", device)
    endpoint = f"{TRANSPORT_IPS[index]}:{endpoint_port}"
    client_config = (
        b"[Interface]\nPrivateKey = " + keys[1]
        + f"\nAddress = {TUNNEL_ADDRESS}/32\nDNS = {PEER_ADDRESS}\n[Peer]\nPublicKey = ".encode()
        + public[0] + f"\nAllowedIPs = 0.0.0.0/0\nEndpoint = {endpoint}\n".encode()
    )
    resource = resource_name(PROFILES[index])
    namespace.create_namespace(resource, parse_wireguard(client_config), endpoint)
    assert probes.route_guard_present(resource), "Aturan nftables profil tidak terverifikasi"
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


def connect(port: int, *, request: int = 1, ipv6: bool = False) -> socket.socket:
    connection = socket.create_connection((socks.LOOPBACK, port), timeout=2)
    try:
        connection.sendall(socks.SOCKS_GREETING)
        assert receive_exact(connection, 2) == socks.SOCKS_ACCEPTED
        address = (
            b"\x04" + socket.inet_pton(socket.AF_INET6, "2001:db8::10")
            if ipv6 else b"\x03" + bytes([len(DNS_NAME)]) + DNS_NAME
        )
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
    return (ip("-4", "route", "show", "table", "all"), ip("-6", "route", "show", "table", "all"),
            Path("/etc/resolv.conf").read_bytes(),
            commands.run(["nft", "list", "ruleset"]).stdout)


def run_cli(store: ProfileStore, *args: str) -> tuple[dict, int]:
    def via_admin(arguments: list[str], _data: bytes | None) -> tuple[dict, int]:
        reply = io.StringIO()
        with contextlib.redirect_stdout(reply), patch.object(sys, "argv", ["admin", *arguments]):
            code = admin.main()
        return json.loads(reply.getvalue()), code

    output = io.StringIO()
    with (
        patch.object(admin, "ProfileStore", return_value=store),
        patch.object(admin, "check_owner"),
        patch("vpn_manager.linux.systemd.service_state", return_value="active"),
        patch.object(cli, "_call_admin", side_effect=via_admin),
        contextlib.redirect_stdout(output),
    ):
        code = cli.main([*args, "--json"])
    return json.loads(output.getvalue()), code


def run_test(scratch: Path) -> None:
    ip("link", "set", "lo", "up")
    for transport in TRANSPORT_IPS:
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
            report["host_ip_check"], code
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
                ["ip", "netns", "exec", resource, "getent", "-s", "dns", "ahostsv4",
                 DNS_NAME.decode()]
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
            inners[index] = start_child("inner", profile, str(socks.RELAY_DIRECTORY), device=resource)
            cleanup.callback(cleanup_child, inners[index])
            wait_for_proxy(port, hosts[index])
            assert_echo(port, profile)
        assert before == network_snapshot(), "Rute, DNS atau firewall ruang luar berubah"
    assert before == network_snapshot(), "Keadaan jaringan berubah setelah pembersihan"
    print("Lulus: dua tunnel kernel, DNS, IP HTTPS dan kesiapan CLI, "
          "shutdown SIGTERM, putus terpisah, IPv6, UDP, serta loopback.")


def main() -> None:
    role, *arguments = sys.argv[1:]
    if role == "peer":
        serve_peer(arguments[0], Path(arguments[1]))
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
    run_test(Path(role))


if __name__ == "__main__":
    main()
