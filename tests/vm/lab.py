"""Drive a disposable QEMU guest from a network namespace with no external route."""

import json
import os
import socket
import struct
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path

import kernel_isolation as fixtures
import pexpect

GUEST = "ubuntu@10.0.2.15"
SCRIPT = "sudo /bin/bash /opt/vpn-lab/tests/vm/guest.sh"
LAB = Path.cwd()


def ssh(command: str, data: bytes | None = None) -> str:
    result = subprocess.run(
        ["ssh", "-i", "owner", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6",
         "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={LAB}/hosts",
         GUEST, command], check=False, input=data, stdout=subprocess.PIPE, timeout=70,
    )
    output = result.stdout.decode().strip()
    if result.returncode:
        print(output[-1200:])
        raise RuntimeError(f"Guest command failed: {command}")
    return output


def login(vm: pexpect.spawn) -> None:
    vm.expect(r"ubuntu@[^\r\n]*\$ ", timeout=190)
    vm.sendline("printf 'SERIAL_%s\\n' READY")
    vm.expect_exact("SERIAL_READY", timeout=10)


def reboot(vm: pexpect.spawn) -> None:
    vm.sendline("sudo systemctl reboot")
    # Wait past the previous shell prompt, then demand a new login.
    vm.expect("Ubuntu 24.04", timeout=150)
    login(vm)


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


def scenarios(vm: pexpect.spawn, tap: socket.socket, config: bytes) -> None:
    login(vm)
    ssh(f"{SCRIPT} baseline")
    assert {68, 92} <= packets(tap), "Missing host or Docker positive control"
    print("PASS serial login, SSH and physical host/bridge paths", flush=True)
    ssh("umask 077; cat >primary.conf && vpn import primary.conf primary && rm primary.conf", config)
    print(ssh("vpn main primary --dry-run --verbose"))
    applied = json.loads(ssh("vpn main primary --apply --json || { sudo cat /run/lab-check; exit 1; }"))
    ssh("vpn confirm " + applied["transaction_id"])
    packets(tap)
    ssh(f"{SCRIPT} tunnel")
    no_leak(tap, "WireGuard, resolved DNS, new SSH session, Docker restart")
    ssh("vpn down primary")
    ssh(f"{SCRIPT} blocked")
    no_leak(tap, "disconnected host and Docker before and after restart")
    ssh(f"{SCRIPT} arm-boot")
    reboot(vm)
    ssh(f"{SCRIPT} protected")
    no_leak(tap, "confirmed guard before networkd after reboot")
    ssh(f"{SCRIPT} fail-next")
    reboot(vm)
    vm.sendline(f"{SCRIPT} failed && printf 'GUARD_%s\\n' BLOCKED")
    vm.expect_exact("GUARD_BLOCKED", timeout=40)
    no_leak(tap, "boot failure, local serial shell and blocked host/bridge")
    reboot(vm)
    ssh(f"{SCRIPT} protected")
    no_leak(tap, "guard restored after failure")
    ssh("vpn recovery release --allow-direct")
    ssh(f"{SCRIPT} recovered")
    assert {68, 92} <= packets(tap)
    start = time.monotonic()
    transaction = json.loads(ssh("vpn main primary --apply --json || { sudo cat /run/lab-check; exit 1; }"))["transaction_id"]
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


def main() -> None:
    assert __debug__ and os.getuid() == 0 and not fixtures.ip("route")
    assert socket.if_nameindex() == [(1, "lo")]
    uid = os.environ["SUDO_UID"]
    fixtures.ip("link", "set", "lo", "up")
    fixtures.ip("tuntap", "add", "dev", "tap0", "mode", "tap", "user", uid)
    fixtures.ip("link", "set", "tap0", "up")
    for address in ("10.0.2.2/24", "192.0.2.12/32", f"{fixtures.IP_CHECK_ADDRESS}/32"):
        fixtures.ip("addr", "add", address, "dev", "tap0")
    config = fixtures.make_client(2)
    with ExitStack() as stack:
        peer = fixtures.start_child("peer", "primary", str(LAB), device="test-peer-2")
        stack.callback(fixtures.cleanup_child, peer)
        tap = stack.enter_context(socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3)))
        tap.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 * 1024 * 1024)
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
