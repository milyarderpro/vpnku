"""Drive a disposable QEMU guest from a network namespace with no external route."""

import json
import os
import socket
import socketserver
import struct
import subprocess
import threading
import time
from contextlib import ExitStack
from pathlib import Path

import kernel_isolation as fixtures
import pexpect

GUEST = "ubuntu@10.0.2.15"
SCRIPT = "sudo /bin/bash /opt/vpn-lab/tests/vm/guest.sh"
LAB = Path.cwd()


def ssh(command: str, data: bytes | None = None, *, code: int = 0) -> str:
    result = subprocess.run(
        ["ssh", "-i", "owner", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6",
         "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={LAB}/hosts",
         GUEST, command], check=False, input=data, stdout=subprocess.PIPE, timeout=70,
    )
    output = result.stdout.decode().strip()
    if result.returncode != code:
        print(output[-1200:])
        raise RuntimeError(f"Guest command failed: {command}")
    return output


def login(vm: pexpect.spawn) -> None:
    vm.expect(r"ubuntu@[^\r\n]*\$ ", timeout=190)
    vm.sendline("printf 'SERIAL_%s\\n' READY")
    vm.expect_exact("SERIAL_READY", timeout=10)


def reboot(vm: pexpect.spawn, *, expect_lan: bool = True) -> None:
    vm.sendline("sudo systemctl reboot")
    # Wait past the previous shell prompt, then demand a new login.
    vm.expect("Ubuntu 24.04", timeout=150)
    login(vm)
    # Confirm actual Docker traffic on the console before the first SSH check.
    vm.sendline(f"{SCRIPT} boot-probe && printf 'DOCKER_BOOT_%s\\n' SEEN")
    vm.expect_exact("DOCKER_BOOT_SEEN", timeout=40)
    print("PASS Docker sent its boot probe before SSH checks", flush=True)
    if expect_lan:
        vm.sendline(f"{SCRIPT} boot-lan && printf 'BOOT_LAN_%s\\n' READY")
        vm.expect_exact("BOOT_LAN_READY", timeout=40)


def packets(tap: socket.socket) -> set[int]:
    """Include every inbound guest packet since the last check, including boot."""
    sizes = set()
    while True:
        try:
            packet, address = tap.recvfrom(65535)
        except BlockingIOError:
            # Linux SOL_PACKET / PACKET_STATISTICS returns received and dropped counts.
            _, dropped = struct.unpack("II", tap.getsockopt(263, 6, 8))
            assert dropped == 0, "Incomplete TAP observation"
            return sizes
        if address[2] == socket.PACKET_OUTGOING or packet[12:14] != b"\x08\x00":
            continue
        if packet[30:34] == socket.inet_aton(fixtures.IP_CHECK_ADDRESS):
            sizes.add(int.from_bytes(packet[16:18], "big"))
        if packet[23] in (6, 17) and packet[36:38] == b"\x00\x35":
            sizes.add(0)


def no_leak(tap: socket.socket, stage: str) -> None:
    observed = packets(tap)
    assert not observed, (stage, observed)
    print("PASS", stage, flush=True)


def expect_refusal(check: str, state: str) -> None:
    preview = json.loads(ssh("vpn main primary --dry-run --json", code=1))
    refused = json.loads(ssh("vpn main primary --apply --json", code=1))
    assert preview["checks"][check] == state, preview
    assert any(
        reason["check"] == check and reason["message"] == refused["message"]
        for reason in preview["reasons"]
    ), (preview, refused)


def scenarios(vm: pexpect.spawn, tap: socket.socket, config: bytes) -> None:
    login(vm)
    ssh(f"{SCRIPT} firewall-conflict")
    ssh("umask 077; cat >primary.conf && vpn import primary.conf primary && rm primary.conf", config)
    expect_refusal("firewall", "service_unsupported")
    ssh(f"{SCRIPT} firewall-disabled")
    expect_refusal("firewall", "service_unsupported")
    ssh(f"{SCRIPT} firewall-compatible")
    print("PASS global nftables reload and matching refusal with UFW and unmasked service", flush=True)
    # Keep all three measured restarts separate from Docker's initial
    # start, without changing the stock unit's 60-second rate limit.
    time.sleep(65)
    ssh(f"{SCRIPT} baseline")
    assert {0, 68, 92} <= packets(tap), "Missing physical DNS, host or Docker positive control"
    print("PASS serial login, SSH, physical host/bridge, and uplink-bound LAN DNS", flush=True)
    ssh(f"{SCRIPT} public-gateway-add")
    expect_refusal("host_routes", "gateway_unsupported")
    ssh(f"{SCRIPT} public-gateway-remove")
    print("PASS preview/apply refuse a public default gateway without activation", flush=True)
    ssh(f"{SCRIPT} public-route-add")
    expect_refusal("host_routes", "conflict")
    ssh(f"{SCRIPT} public-route-remove")
    print("PASS preflight refuses a public non-default route via the uplink", flush=True)
    print(ssh("vpn main primary --dry-run --verbose"))
    applied = json.loads(ssh("vpn main primary --apply --json"))
    ssh("vpn confirm " + applied["transaction_id"])
    packets(tap)
    ssh(f"{SCRIPT} firewall-reload")
    ssh(f"{SCRIPT} tunnel")
    no_leak(tap, "UFW reload, WireGuard DNS and old/new Docker flows across two restarts")
    # The command must survive on the existing session, and a fresh login must work.
    added = json.loads(ssh("vpn exclude add subnet 10.0.2.0/24 --json"))
    ssh("vpn confirm " + added["transaction_id"])
    ssh("vpn exclude remove " + str(added["exclusions"][-1]["id"]))
    no_leak(tap, "SSH across overlapping Direct subnet")
    ssh(f"{SCRIPT} direct")
    observed = packets(tap)
    assert 0 in observed and len(observed) > 1, "Missing physical DNS or HTTPS traffic"
    print("PASS Direct probe refusal, physical DNS and HTTPS with Docker", flush=True)
    ssh(f"{SCRIPT} late-bridge-start")
    no_leak(tap, "new Docker bridge uses tunnel NAT but loses the return path")
    ssh("vpn down primary")
    ssh(f"{SCRIPT} late-bridge-down")
    ssh(f"{SCRIPT} blocked")
    no_leak(tap, "disconnected host and Docker, including the late bridge, before and after restart")
    ssh(f"{SCRIPT} arm-boot")
    reboot(vm)
    ssh(f"{SCRIPT} protected")
    no_leak(tap, "confirmed guard before networkd after reboot")
    ssh(f"{SCRIPT} firewall-fail-next")
    reboot(vm, expect_lan=False)
    vm.sendline(f"{SCRIPT} firewall-failed && printf 'FIREWALL_%s\\n' BLOCKED")
    vm.expect_exact("FIREWALL_BLOCKED", timeout=40)
    no_leak(tap, "incompatible firewall at boot, local shell and no networkd")
    reboot(vm)
    ssh(f"{SCRIPT} protected")
    no_leak(tap, "compatible boot after firewall test")
    ssh(f"{SCRIPT} fail-next")
    reboot(vm, expect_lan=False)
    vm.sendline(f"{SCRIPT} failed && printf 'GUARD_%s\\n' BLOCKED")
    vm.expect_exact("GUARD_BLOCKED", timeout=40)
    no_leak(tap, "boot failure, local serial shell and blocked host/bridge")
    reboot(vm)
    ssh(f"{SCRIPT} protected")
    no_leak(tap, "guard restored after failure")
    print(ssh(f"{SCRIPT} lose-guard"), flush=True)
    no_leak(tap, "missing guard table: bound LAN DNS, host and both Docker bridges")
    missing = json.loads(ssh("vpn status --json"))
    assert missing["main_vpn"]["protection"] == "unverified", missing
    restored = json.loads(ssh("vpn down primary --json"))
    assert restored["main_vpn"]["protection"] == "active", restored
    ssh(f"{SCRIPT} release-without-guard")
    ssh("vpn recovery release --allow-direct")
    ssh("sudo nft list table inet vpn_lab_external")
    ssh(f"{SCRIPT} recovered")
    ssh(f"{SCRIPT} late-bridge-recovered")
    assert {68, 92, 100} <= packets(tap), "Missing physical Docker late-bridge positive control"
    ssh(f"{SCRIPT} public-route-remove")
    start = time.monotonic()
    try:
        transaction = json.loads(ssh("vpn main primary --apply --json"))["transaction_id"]
    except RuntimeError:
        print(ssh(
            "ip -j -4 route show table all; ip -j -6 route show table all; "
            "ip -j -d -4 rule show; ip -j -d -6 rule show; "
            "ip -j -d link show; sudo nft list tables"
        ), flush=True)
        raise
    unit = "vpn-manager-recovery@" + transaction
    print("CLI and SSH session ended. Waiting for the independent 180s timer.", flush=True)
    time.sleep(165)
    ssh(f"systemctl is-active {unit}.timer && sudo test -f /var/lib/vpn-manager/recovery.json")
    time.sleep(20)
    ssh(f"sudo journalctl -b -u {unit}.service --no-pager | grep -F 'VPN Manager: recovery completed.'")
    ssh(f"{SCRIPT} recovered")
    assert 180 <= time.monotonic() - start < 240
    assert {68, 92} <= packets(tap)
    print("PASS automatic systemd rollback after CLI exit", flush=True)
    ssh(f"{SCRIPT} firewall-restore-disabled")
    ssh("true")
    print("PASS manual unmask restores disabled/inactive nftables with UFW and fresh SSH", flush=True)


def main() -> None:
    assert __debug__ and os.getuid() == 0 and not fixtures.ip("route")
    assert socket.if_nameindex() == [(1, "lo")]
    uid = os.environ["SUDO_UID"]
    fixtures.ip("link", "set", "lo", "up")
    fixtures.ip("tuntap", "add", "dev", "tap0", "mode", "tap", "user", uid)
    fixtures.ip("link", "set", "tap0", "up")
    for address in ("10.0.2.2/24", "192.0.2.12/32", f"{fixtures.IP_CHECK_ADDRESS}/32"):
        fixtures.ip("addr", "add", address, "dev", "tap0")
    fixtures.ip("addr", "add", fixtures.HOST_DNS_ADDRESS + "/32", "dev", "tap0")
    config = fixtures.make_client(2)
    with ExitStack() as stack:
        lan_dns = stack.enter_context(socketserver.UDPServer(("10.0.2.2", 53), fixtures.Resolver))
        threading.Thread(target=lan_dns.serve_forever, daemon=True).start()
        stack.callback(lan_dns.shutdown)
        physical = fixtures.start_child("peer", "host", str(LAB))
        stack.callback(fixtures.cleanup_child, physical)
        peer = fixtures.start_child("peer", "primary", str(LAB), device="test-peer-2")
        stack.callback(fixtures.cleanup_child, peer)
        tap = stack.enter_context(socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3)))
        # SO_RCVBUFFORCE is per socket and does not change the runner sysctls.
        tap.setsockopt(socket.SOL_SOCKET, 33, 8 * 1024 * 1024)
        tap.bind(("tap0", 0))
        tap.setblocking(False)
        vm = pexpect.spawn("/usr/bin/setpriv", [
            "--reuid", uid, "--regid", os.environ["SUDO_GID"], "--init-groups",
            "qemu-system-x86_64", "-accel", os.environ["ACCEL"], "-m", "3072", "-smp", "2",
            "-display", "none", "-monitor", "none", "-serial", "stdio",
            "-drive", "file=guest.img,if=virtio,format=qcow2",
            "-netdev", "tap,id=lab,ifname=tap0,script=no,downscript=no",
            "-device", "virtio-net-pci,netdev=lab,mac=52:54:00:12:34:56",
        ], encoding="utf-8", codec_errors="replace", echo=False)
        stack.callback(vm.close, force=True)
        try:
            scenarios(vm, tap, config)
        except (pexpect.TIMEOUT, pexpect.EOF):
            print(vm.before[-1200:])
            raise RuntimeError("Guest serial console did not respond") from None


if __name__ == "__main__":
    main()
