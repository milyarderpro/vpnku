"""Exercise provider DNAT from a separate client namespace, without source NAT."""

import json
import re
import socket
import subprocess
import time
from contextlib import ExitStack

from kernel_isolation import TRANSPORT_IPS, cleanup_child, ip
from lab import (
    LAB,
    desktop_user,
    fresh_login,
    login,
    mesh_check,
    no_leak,
    packets,
    ssh,
    start_desktop,
    wait_for,
)

CLIENT = "198.51.100.2"
OTHER_CLIENT = "198.51.100.3"
PUBLIC_IP = "198.51.100.1"
PREFIX = ["ip", "netns", "exec", "public-client"]
SSH_ARGS = [
    "ssh",
    "-i",
    "owner",
    "-o",
    "BatchMode=yes",
    "-o",
    "ConnectTimeout=3",
    "-o",
    "StrictHostKeyChecking=accept-new",
    "-o",
    f"UserKnownHostsFile={LAB}/hosts",
    "-p",
    "38043",
]


def provider(stack: ExitStack) -> None:
    ip("netns", "add", "public-client")
    stack.callback(ip, "netns", "del", "public-client")
    ip(
        "link",
        "add",
        "provider",
        "type",
        "veth",
        "peer",
        "name",
        "client",
        "netns",
        "public-client",
    )
    for address in (CLIENT, OTHER_CLIENT):
        ip("-n", "public-client", "addr", "add", address + "/24", "dev", "client")
    ip("-n", "public-client", "link", "set", "client", "up")
    ip("addr", "add", PUBLIC_IP + "/24", "dev", "provider")
    ip("link", "set", "provider", "up")
    subprocess.run(["sysctl", "-qw", "net.ipv4.ip_forward=1"], check=True)
    subprocess.run(
        ["nft", "-f", "-"],
        check=True,
        input=b"""
        table ip provider_lab {
            chain ingress {
                type nat hook prerouting priority dstnat; policy accept;
                iifname "provider" ip daddr 198.51.100.1 tcp dport 38043 dnat to 10.0.2.15:22
                iifname "provider" ip daddr 198.51.100.1 tcp dport 43890 dnat to 10.0.2.15:3389
            }
        }
    """,
    )


def public_ssh(*, source: str = CLIENT, reachable: bool = True) -> None:
    result = subprocess.run(
        [*PREFIX, *SSH_ARGS, "-b", source, f"ubuntu@{PUBLIC_IP}", "true"],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if reachable:
        if result.returncode:
            print(
                ssh(
                    "ip -4 rule show; sudo nft list table inet vpn_manager_main || true; "
                    f"sudo conntrack -L -p tcp --orig-src {CLIENT} || true"
                ),
                flush=True,
            )
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode == 255 and "timed out" in result.stderr, result.stderr


def public_rdp(*, source: str = CLIENT, reachable: bool = True) -> None:
    probe = """
import socket, sys
try:
    with socket.create_connection((sys.argv[1], 43890), timeout=2, source_address=(sys.argv[2], 0)):
        pass
except TimeoutError:
    sys.exit(2)
"""
    result = subprocess.run(
        [*PREFIX, "/usr/bin/python3", "-c", probe, PUBLIC_IP, source], timeout=5, check=False
    )
    assert result.returncode == (0 if reachable else 2)


def baseline(stack: ExitStack) -> None:
    provider(stack)
    public_ssh()
    public_rdp()
    assert "via 10.0.2.2" in ssh(f"ip -4 route get {CLIENT} from 10.0.2.15")
    print("PASS provider DNAT and both guest listeners with main VPN off", flush=True)
    ssh(
        "sudo nft -f -",
        b"""
        add table inet public_admin_evidence
        add counter inet public_admin_evidence public_syn
        add counter inet public_admin_evidence public_vpn_reply
        add counter inet public_admin_evidence public_original_egress
        add chain inet public_admin_evidence public_in { type filter hook input priority 110; }
        add chain inet public_admin_evidence public_out { type filter hook output priority 110; }
        add chain inet public_admin_evidence public_post { type filter hook postrouting priority 110; }
        add rule inet public_admin_evidence public_in ip saddr 198.51.100.2 tcp dport { 22, 3389 } counter name public_syn
        add rule inet public_admin_evidence public_out oifname vpmmain0 ip daddr 198.51.100.2 tcp sport { 22, 3389 } counter name public_vpn_reply
        add rule inet public_admin_evidence public_post oifname != vpmmain0 ip daddr 198.51.100.2 ct direction original counter name public_original_egress
    """,
    )
    applied = json.loads(ssh("vpn main primary --apply --json"))
    mesh_check(existing=True)
    ssh("vpn confirm " + applied["transaction_id"])
    assert "dev vpmmain0" in ssh(f"ip -4 route get {CLIENT} from 10.0.2.15")
    public_ssh(reachable=False)
    public_rdp(reachable=False)
    for name in ("public_syn", "public_vpn_reply"):
        objects = json.loads(ssh(f"sudo nft -j list counter inet public_admin_evidence {name}"))[
            "nftables"
        ]
        assert objects[-1]["counter"]["packets"] > 0, objects
    print(
        "PASS default-off regression: DNAT reaches guest and public replies leave via WireGuard",
        flush=True,
    )


def activate(command: str) -> str:
    report = json.loads(ssh(command + " --apply --json"))
    assert report["timeout_seconds"] == 180
    return report["transaction_id"]


def upgrade(*, with_grants: bool = False) -> None:
    snapshot = (
        "sudo nft -s list table inet vpn_manager_main; sudo nft -s list table inet vpn_manager_dns; "
        "ip -4 rule show; ip -4 route show table all; resolvectl dns; "
        "sudo sha256sum /var/lib/vpn-manager/main.json /etc/vpn-manager/settings.json"
    )
    before = ssh(snapshot)
    grants = json.loads(ssh("vpn public-admin list --json"))["public_admin"] if with_grants else []
    ssh("sudo unshare --mount --propagation private bash /opt/vpn-lab/tests/vm/release.sh upgrade")
    assert ssh(snapshot) == before, "Upgrade modified the active VPN network or saved state"
    assert json.loads(ssh("vpn public-admin list --json"))["public_admin"] == grants
    if with_grants:
        mode = json.loads(ssh("vpn public-access show --json"))
        assert mode["schema_version"] == 1 and mode["public_access"] == "restricted", mode
        assert {grant["service"] for grant in grants} == {"ssh", "xrdp"}, grants
        print(
            "PASS 5B upgrade preserves Restricted, both grants and the active network", flush=True
        )
    else:
        print(
            "PASS v1.0.0 upgrade keeps both services off and the active network unchanged",
            flush=True,
        )


def permitted_logins(stack: ExitStack) -> tuple[list[str], subprocess.Popen]:
    control = [*PREFIX, *SSH_ARGS, "-S", str(LAB / "public-ssh")]
    target = f"ubuntu@{PUBLIC_IP}"
    master = subprocess.Popen([*control, "-M", "-N", "-b", CLIENT, target])
    stack.callback(cleanup_child, master)
    deadline = time.monotonic() + 8
    while not (LAB / "public-ssh").exists():
        assert master.poll() is None and time.monotonic() < deadline
        time.sleep(0.1)
    desktop = start_desktop(
        stack, desktop_user("rdpold"), "rdpold", address=f"{PUBLIC_IP}:43890", prefix=tuple(PREFIX)
    )
    return [*control, target], desktop


def old_rdp(desktop: subprocess.Popen, phase: str) -> None:
    def acked() -> int:
        output = ssh(f"ss -tin state established '( sport = :3389 and dst {CLIENT} )'")
        matches = re.findall(r"bytes_acked:(\d+)", output)
        assert len(matches) == 1, output
        return int(matches[0])

    before = acked()
    ssh(
        "sudo -u rdpold bash -c 'mapfile -t display < ~/lab-desktop; "
        "DISPLAY=${display[0]} XAUTHORITY=${display[1]} xmessage -timeout 2 -center " + phase + "'"
    )
    assert desktop.poll() is None and acked() > before, (
        "Old public desktop stopped exchanging TCP data"
    )


def check_admin(control: list[str], desktop: subprocess.Popen, phase: str) -> None:
    subprocess.run([*control[:-1], "-O", "check", control[-1]], check=True, timeout=5)
    subprocess.run([*control, "true"], check=True, timeout=6)
    public_ssh()
    old_rdp(desktop, phase)
    fresh_login(phase, address=f"{PUBLIC_IP}:43890", prefix=tuple(PREFIX))
    mesh_check(existing=True)


def internet(tap: socket.socket, phase: str, *, blocked: bool = False) -> None:
    packets(tap)
    ssh("sudo resolvectl flush-caches")
    probe = "curl -4fsS --max-time 4 https://api.ipify.org/"
    if blocked:
        ssh("! " + probe)
        ssh("! ping -q -c 1 -W 1 93.184.215.14")
    else:
        assert ssh(probe) == "8.8.4.4"
    # The approved admin IP is also an ordinary outbound destination here.
    ssh(f"! ping -q -c 1 -W 1 {CLIENT}")
    if phase != "boot with tunnel off":
        counter = ssh("sudo nft -j list counter inet public_admin_evidence public_original_egress")
        assert json.loads(counter)["nftables"][-1]["counter"]["packets"] == 0, counter
    no_leak(tap, f"DNS and ordinary traffic stay protected ({phase})")


def scenarios(vm, stack: ExitStack, tap: socket.socket, *, automatic: bool = False) -> None:
    baseline(stack)
    if not automatic:
        upgrade()
    device = ssh(
        "ip -4 -j route show table main default | python3 -c 'import json,sys; "
        'print(json.load(sys.stdin)[0]["dev"])\''
    )
    grant = f"--interface {device} --local 10.0.2.15 --source {CLIENT}"
    allow_ssh = f"vpn public-admin enable ssh --port 22 {grant}"
    allow_rdp = f"vpn public-admin enable xrdp --port 3389 {grant}"
    assert json.loads(ssh(allow_ssh + " --dry-run --json"))["dry_run"]
    assert json.loads(ssh("vpn public-admin list --json"))["public_admin"] == []
    ssh(allow_ssh.replace("--port 22", "--port 2222") + " --apply --json", code=1)
    token = activate(allow_ssh)
    ssh("vpn confirm " + token)
    public_ssh()
    public_rdp(reachable=False)
    token = activate(allow_rdp)
    public_rdp()
    ssh("vpn rollback " + token)
    public_ssh()
    public_rdp(reachable=False)
    ssh("vpn confirm " + activate(allow_rdp))
    public_ssh(source=OTHER_CLIENT, reachable=False)
    public_rdp(source=OTHER_CLIENT, reachable=False)
    ssh(f"vpn exclude add ip {CLIENT} --json", code=2)
    print("PASS per-service grants, rejected source/listener and rollback", flush=True)

    if automatic:
        upgrade(with_grants=True)
        public_ssh()
        public_ssh(source=OTHER_CLIENT, reachable=False)
        public_rdp(source=OTHER_CLIENT, reachable=False)
        mode = json.loads(ssh("vpn public-access set automatic --dry-run --json"))
        assert mode["dry_run"] and mode["public_access"] == "automatic", mode
        public_ssh(source=OTHER_CLIENT, reachable=False)
        token = activate("vpn public-access set automatic")
        public_ssh(source=OTHER_CLIENT)
        public_rdp(source=OTHER_CLIENT)
        ssh("vpn confirm " + token)

    ssh("vpn kill-switch primary on && vpn up lab-a && vpn up lab-b")
    with ExitStack() as sessions:
        control, desktop = permitted_logins(sessions)
        check_admin(control, desktop, "active")
        internet(tap, "active")
        endpoint = TRANSPORT_IPS[2] + "/32"
        ip("addr", "del", endpoint, "dev", "tap0")
        try:
            ssh("sudo ip link delete vpmmain0")
            internet(tap, "link loss", blocked=True)
            check_admin(control, desktop, "loss")
            if automatic:
                public_ssh(source=OTHER_CLIENT)
            proxy = "curl -fsS --max-time 4 --socks5-hostname 127.0.0.1:{} https://api.ipify.org/"
            assert ssh(proxy.format(1080)) == "8.8.8.8"
            assert ssh(proxy.format(1081)) == "1.1.1.1"
        finally:
            ip("addr", "add", endpoint, "dev", "tap0")
        wait_for("vpn ready primary >/dev/null 2>&1")
        check_admin(control, desktop, "reconnected")
        internet(tap, "reconnected")
        if automatic:
            public_ssh(source=OTHER_CLIENT)
        else:
            token = activate("vpn public-admin disable ssh")
            public_ssh(reachable=False)
            old_rdp(desktop, "revokedssh")
            ssh("vpn confirm " + token)
            ssh("vpn confirm " + activate(allow_ssh))
            public_ssh()

    # An opted-in policy changes the boot guard. Reboot only for that delta.
    ssh("vpn autostart primary off")
    vm.sendline("sudo systemctl reboot")
    vm.expect("Ubuntu 24.04", timeout=150)
    login(vm)
    wait_for(
        "systemctl is-active --quiet vpn-manager-recovery-boot.service && ! ip link show vpmmain0"
    )
    public_ssh(source=OTHER_CLIENT if automatic else CLIENT)
    fresh_login("boot", address=f"{PUBLIC_IP}:43890", prefix=tuple(PREFIX))
    internet(tap, "boot with tunnel off", blocked=True)
    print("PASS Public Access after boot with tunnel off", flush=True)
