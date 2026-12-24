"""Exercise provider DNAT from a separate client namespace, without source NAT."""

import json
import socket
import subprocess
from contextlib import ExitStack

from kernel_isolation import ip
from lab import LAB, SCRIPT, mesh_check, ssh

CLIENT = "198.51.100.2"
OTHER_CLIENT = "198.51.100.3"
PUBLIC_IP = "198.51.100.1"
PREFIX = ["ip", "netns", "exec", "public-client"]
SSH_ARGS = ["ssh", "-i", "owner", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3",
            "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={LAB}/hosts",
            "-p", "38043"]


def provider(stack: ExitStack) -> None:
    ip("netns", "add", "public-client")
    stack.callback(ip, "netns", "del", "public-client")
    ip("link", "add", "provider", "type", "veth", "peer", "name", "client", "netns", "public-client")
    for address in (CLIENT, OTHER_CLIENT):
        ip("-n", "public-client", "addr", "add", address + "/24", "dev", "client")
    ip("-n", "public-client", "link", "set", "client", "up")
    ip("addr", "add", PUBLIC_IP + "/24", "dev", "provider")
    ip("link", "set", "provider", "up")
    subprocess.run(["sysctl", "-qw", "net.ipv4.ip_forward=1"], check=True)
    subprocess.run(["nft", "-f", "-"], check=True, input=b"""
        table ip provider_lab {
            chain ingress {
                type nat hook prerouting priority dstnat; policy accept;
                iifname "provider" ip daddr 198.51.100.1 tcp dport 38043 dnat to 10.0.2.15:22
                iifname "provider" ip daddr 198.51.100.1 tcp dport 43890 dnat to 10.0.2.15:3389
            }
        }
    """)


def public_ssh(*, source: str = CLIENT, reachable: bool = True) -> None:
    result = subprocess.run([*PREFIX, *SSH_ARGS, "-b", source, f"ubuntu@{PUBLIC_IP}", "true"],
                            check=False, capture_output=True, text=True, timeout=10)
    if reachable:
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
    result = subprocess.run([*PREFIX, "/usr/bin/python3", "-c", probe, PUBLIC_IP, source],
                            timeout=5, check=False)
    assert result.returncode == (0 if reachable else 2)


def scenarios(stack: ExitStack, tap: socket.socket) -> None:
    from lab import no_leak, packets

    provider(stack)
    public_ssh()
    public_rdp()
    assert "via 10.0.2.2" in ssh(f"ip -4 route get {CLIENT} from 10.0.2.15")
    print("PASS provider DNAT and both guest listeners with main VPN off", flush=True)
    ssh("sudo nft -f -", b"""
        add table inet public_admin_evidence
        add counter inet public_admin_evidence public_syn
        add counter inet public_admin_evidence public_vpn_reply
        add chain inet public_admin_evidence public_in { type filter hook input priority 110; }
        add chain inet public_admin_evidence public_out { type filter hook output priority 110; }
        add rule inet public_admin_evidence public_in ip saddr 198.51.100.2 tcp dport { 22, 3389 } counter name public_syn
        add rule inet public_admin_evidence public_out oifname vpmmain0 ip daddr 198.51.100.2 tcp sport { 22, 3389 } counter name public_vpn_reply
    """)
    applied = json.loads(ssh("vpn main primary --apply --json"))
    mesh_check(existing=True)
    ssh("vpn confirm " + applied["transaction_id"])
    assert "dev vpmmain0" in ssh(f"ip -4 route get {CLIENT} from 10.0.2.15")
    public_ssh(reachable=False)
    public_rdp(reachable=False)
    for name in ("public_syn", "public_vpn_reply"):
        objects = json.loads(ssh(f"sudo nft -j list counter inet public_admin_evidence {name}"))["nftables"]
        assert objects[-1]["counter"]["packets"] > 0, objects
    print("PASS default-off regression: DNAT reaches guest and public replies leave via WireGuard",
          flush=True)
    packets(tap)
    ssh(f"{SCRIPT} firewall-check")
    no_leak(tap, "Stage 5 default-off guard keeps host DNS and ordinary traffic off the uplink")
