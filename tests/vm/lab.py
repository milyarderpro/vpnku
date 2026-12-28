"""Drive a disposable QEMU guest from a network namespace with no external route."""

import json
import os
import secrets
import socket
import socketserver
import struct
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

import kernel_isolation as fixtures
import pexpect
import real_mesh

GUEST = "ubuntu@10.0.2.15"
SCRIPT = "sudo /bin/bash /opt/vpn-lab/tests/vm/guest.sh"
LAB = Path.cwd()
REAL = os.environ.get("LAB_UFW") == "inactive"
SCENARIO = os.environ.get("LAB_SCENARIO")
PUBLIC = SCENARIO in {"public-admin", "automatic-public-access"}


def ssh(
    command: str,
    data: bytes | None = None,
    *,
    code: int = 0,
    mesh: bool = False,
    control: bool = False,
    timeout: int = 70,
) -> str:
    result = subprocess.run(
        [
            "ssh",
            "-i",
            "owner",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=6",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            f"UserKnownHostsFile={LAB}/hosts",
            *(["-S", str(LAB / "mesh-ssh")] if control else []),
            "ubuntu@100.64.10.1" if mesh else GUEST,
            command,
        ],
        check=False,
        input=data,
        stdout=subprocess.PIPE,
        timeout=timeout,
    )
    output = result.stdout.decode().strip()
    if result.returncode != code:
        print(output[-4000:])
        raise RuntimeError(f"Guest command failed: {command}")
    return output


def wait_for(command: str, *, seconds: int = 65) -> None:
    ssh(f"timeout {seconds}s bash -c 'until {command}; do sleep 1; done'", timeout=seconds + 5)


def mesh_check(existing: bool = False) -> None:
    if REAL:
        wait_for("ip -4 route get 100.64.10.2 2>/dev/null | grep -q tailscale0")
        real_mesh.path_check()
    ssh("true", mesh=True)
    try:
        with socket.create_connection(("100.64.10.1", 3389), timeout=5):
            pass
    except OSError:
        print(
            ssh("ss -Hltn; sudo journalctl -b -u xrdp -u xrdp-sesman --no-pager -n 50"), flush=True
        )
        raise
    if existing:
        subprocess.run(
            ["ssh", "-S", str(LAB / "mesh-ssh"), "-O", "check", "ubuntu@100.64.10.1"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        ssh("true", mesh=True, control=True)
        ssh("ss -Htn state established sport = :3389 | grep -Ff /home/ubuntu/lab-rdp-peer")


def wait_for_xrdp() -> None:
    try:
        wait_for("ss -Hltn sport = :3389 | grep -q :3389", seconds=25)
    except RuntimeError:
        print(ssh("sudo journalctl -b -u xrdp -u xrdp-sesman --no-pager -n 50"), flush=True)
        raise


def start_desktop(
    stack: ExitStack,
    password: str,
    user: str = "ubuntu",
    *,
    address: str = "100.64.10.1",
    prefix: tuple[str, ...] = (),
) -> subprocess.Popen:
    certificate = ssh("sudo openssl x509 -in /etc/xrdp/cert.pem -noout -fingerprint -sha256")
    fingerprint = certificate.split("=", 1)[1]
    assert len(bytes.fromhex(fingerprint.replace(":", ""))) == 32
    rdp = subprocess.Popen(
        [
            *prefix,
            "xvfb-run",
            "-a",
            "xfreerdp",
            f"/v:{address}",
            f"/u:{user}",
            "/from-stdin:force",
            "/sec:tls",
            f"/cert:fingerprint:sha256:{fingerprint}",
            "+disp",
            "/size:900x700",
            "/log-level:ERROR",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
    )
    stack.callback(fixtures.cleanup_child, rdp)
    assert rdp.stdin is not None
    rdp.stdin.write((password + "\n").encode())
    rdp.stdin.close()
    deadline = time.monotonic() + 50
    while rdp.poll() is None and time.monotonic() < deadline:
        if (
            ssh(
                f"sudo test -s /home/{user}/lab-desktop && "
                f"pgrep -u {user} -x xfce4-session >/dev/null && echo ready || true"
            )
            == "ready"
        ):
            break
        time.sleep(1)
    else:
        print(ssh("sudo journalctl -b -u xrdp -u xrdp-sesman --no-pager -n 80"), flush=True)
        raise RuntimeError("XRDP did not start the owner's XFCE session.")
    assert rdp.poll() is None
    if user == "ubuntu":
        ssh(
            "ss -Htn state established sport = :3389 | awk 'NR==1 {print $NF}' "
            "> /home/ubuntu/lab-rdp-peer; test -s /home/ubuntu/lab-rdp-peer"
        )
    return rdp


def desktop_user(user: str) -> str:
    password = secrets.token_hex(16)
    ssh(
        f"sudo useradd -m -s /bin/bash {user} && "
        f"sudo install -m 700 -o {user} /home/ubuntu/.xsession /home/{user}/.xsession && "
        "sudo chpasswd",
        f"{user}:{password}\n".encode(),
    )
    return password


def fresh_login(stage: str, *, address: str = "100.64.10.1", prefix: tuple[str, ...] = ()) -> None:
    if not REAL:
        return
    user = "test" + stage
    password = desktop_user(user)
    with ExitStack() as session:
        start_desktop(session, password, user, address=address, prefix=prefix)
        print(f"PASS fresh XRDP XFCE login: {stage}", flush=True)
    ssh(f"sudo loginctl terminate-user {user}")


def start_mesh_session(stack: ExitStack, password: str) -> None:
    if REAL:
        real_mesh.start(stack, ssh)
    ssh(f"{SCRIPT} mesh-start", f"ubuntu:{password}\n".encode())
    wait_for("ip -4 route get 100.64.10.2 2>/dev/null | grep -q tailscale0")
    wait_for_xrdp()
    mesh_check()
    master = subprocess.Popen(
        [
            "ssh",
            "-M",
            "-S",
            str(LAB / "mesh-ssh"),
            "-i",
            "owner",
            "-o",
            "BatchMode=yes",
            "-o",
            f"UserKnownHostsFile={LAB}/hosts",
            "-N",
            "ubuntu@100.64.10.1",
        ],
        stdin=subprocess.DEVNULL,
    )
    stack.callback(fixtures.cleanup_child, master)
    deadline = time.monotonic() + 10
    while not (LAB / "mesh-ssh").exists():
        assert master.poll() is None and time.monotonic() < deadline
        time.sleep(0.2)
    start_desktop(stack, password)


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


def packets(tap: socket.socket, *, chrome_dns: bool = False) -> set[int]:
    """Include every inbound guest packet since the last check, including boot."""
    sizes = set()
    chrome_query = False
    while True:
        try:
            packet, address = tap.recvfrom(65535)
        except BlockingIOError:
            # Linux SOL_PACKET / PACKET_STATISTICS returns received and dropped counts.
            _, dropped = struct.unpack("II", tap.getsockopt(263, 6, 8))
            assert dropped == 0, "Incomplete TAP observation"
            assert not chrome_dns or chrome_query, "Missing Chrome Direct DNS query on the uplink"
            return sizes
        if address[2] == socket.PACKET_OUTGOING or packet[12:14] != b"\x08\x00":
            continue
        if packet[30:34] == socket.inet_aton(fixtures.IP_CHECK_ADDRESS):
            size = int.from_bytes(packet[16:18], "big")
            if size not in sizes and packet[23] == 17:
                print(
                    "Physical probe UDP ports and size", struct.unpack("!HH", packet[34:38]), size
                )
            sizes.add(size)
        if packet[23] in (6, 17) and packet[36:38] == b"\x00\x35":
            sizes.add(0)
            if b"\x06direct\x05ipify\x03org\x00" in packet.lower():
                chrome_query = True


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


def main_controls(vm: pexpect.spawn, tap: socket.socket) -> None:
    socks_ready = (
        "curl -fsS --max-time 3 --socks5-hostname 127.0.0.1:1080 "
        "https://api.ipify.org/ | grep -Fx 8.8.8.8 >/dev/null"
    )
    applied = json.loads(ssh("vpn main primary --apply --json"))
    ssh("vpn confirm " + applied["transaction_id"])
    ssh("vpn kill-switch primary on")
    ssh("vpn autostart lab-a on && vpn up lab-a && vpn up lab-b")
    ssh("vpn autostart primary off")
    setting = json.loads(ssh("vpn schedule primary 6h --json"))["scheduled_reconnect"]
    assert setting["interval_seconds"] == 21600 and setting["next_at"], setting
    report = json.loads(ssh("vpn down primary --json"))
    assert report["main_vpn"]["protection"] == "default", report
    ssh(f"{SCRIPT} controls-default 51301")
    mesh_check(existing=True)
    fresh_login("manual-down")
    ssh(f"{SCRIPT} arm-boot")
    packets(tap)
    reboot(vm, expect_lan=False)
    ssh(f"{SCRIPT} controls-default 51302")
    ssh("! ip link show vpmmain0")
    wait_for(socks_ready)
    ssh("! systemctl is-active --quiet vpn-manager@lab-b.service")
    resolution = json.loads(ssh("vpn auto-resolve-duplicate-ip lab-a status --json"))[
        "auto_resolve_duplicate_ip"
    ]
    assert resolution["enabled"] and resolution["status"] == "online", resolution
    print("PASS F18: systemd Autostart serves SOCKS5 after unique IP verification", flush=True)
    setting = json.loads(ssh("vpn schedule primary --json"))["scheduled_reconnect"]
    assert setting["interval_seconds"] == 21600 and setting["status"] == "paused", setting
    assert setting["next_at"] is None, setting
    fresh_login("manual-down-boot")
    print(
        "PASS manual Disconnect and reboot without autostart use the original network", flush=True
    )

    ssh("vpn up primary && vpn autostart primary on")
    ssh("vpn ready primary")
    setting = json.loads(ssh("vpn schedule primary --json"))["scheduled_reconnect"]
    assert setting["status"] == "scheduled" and setting["next_at"], setting
    print("PASS Saved schedule waits for Connect after reboot with Autostart Off", flush=True)
    mesh_check()
    endpoint = fixtures.TRANSPORT_IPS[2] + "/32"
    fixtures.ip("addr", "del", endpoint, "dev", "tap0")
    try:
        packets(tap)
        ssh("sudo ip link delete vpmmain0")
        ssh(f"{SCRIPT} link-loss")
        no_leak(tap, "Kill Switch On blocks host and Docker after link loss")
        reboot(vm)
        ssh(f"{SCRIPT} protected")
        fresh_login("switch-on-boot")
        no_leak(tap, "Kill Switch On guards the boot before autostart can connect")

        ssh("vpn kill-switch primary off --allow-direct")
        ssh(f"{SCRIPT} controls-default 51303")
        fresh_login("switch-off")
        reboot(vm, expect_lan=False)
        wait_for(f"{SCRIPT} controls-default 51304 >/dev/null 2>&1", seconds=55)
        fresh_login("switch-off-boot")
        print("PASS Kill Switch Off uses the original network during outage and boot", flush=True)
    finally:
        fixtures.ip("addr", "add", endpoint, "dev", "tap0")
    wait_for("vpn ready primary >/dev/null", seconds=175)
    ssh("curl -4fsS --max-time 8 https://api.ipify.org | grep -Fx 8.8.4.4")
    # The main VPN can recover before the isolated profile completes its own gate check.
    wait_for(socks_ready)
    fresh_login("automatic-return")
    print("PASS systemd retry returns to WireGuard and preserves isolated SOCKS5", flush=True)


def check_chrome(tap: socket.socket, proxy_check: str) -> None:
    print(ssh(f"{SCRIPT} direct-chrome-blocked"), flush=True)
    no_leak(tap, "external firewall blocks Direct without physical DNS or HTTPS")
    with ThreadPoolExecutor(max_workers=1) as executor:
        chrome = executor.submit(ssh, f"{SCRIPT} direct-chrome-allowed", timeout=190)
        try:
            wait_for("test -e /run/vpn-lab-chrome-ready", seconds=100)
        except RuntimeError:
            if chrome.done():
                chrome.result()
            raise
        mesh_check(existing=True)
        fresh_login("chromelive")
        ssh("sudo touch /run/vpn-lab-chrome-checked")
        print(chrome.result(), flush=True)
    observed = packets(tap, chrome_dns=True)
    assert 0 in observed and len(observed) > 1, "Missing physical DNS or HTTPS traffic"
    print("PASS real Chrome Direct DNS on the physical TAP", flush=True)
    if SCENARIO != "direct-docker":
        print(ssh(f"{SCRIPT} direct-installed-apps", timeout=280), flush=True)
        observed = packets(tap, chrome_dns=True)
        assert 0 in observed and len(observed) > 1, "Missing installed-app physical DNS or HTTPS"
        print("PASS installed app DNS and HTTPS on the physical TAP", flush=True)
    ssh(f"{SCRIPT} direct-chrome-finish")
    for port, address in ((1080, "8.8.8.8"), (1081, "1.1.1.1")):
        ssh(proxy_check.format(port, address))
    mesh_check(existing=True)
    fresh_login("chrome")


def check_docker_disconnect(tap: socket.socket) -> None:
    ssh(f"{SCRIPT} late-bridge-start")
    no_leak(tap, "new Docker bridge uses tunnel NAT but loses the return path")
    # Keep the outage in place across Docker restart. A manual down opts out of this guard.
    ssh("sudo systemctl stop vpn-manager-auto@primary.timer && sudo ip link delete vpmmain0")
    ssh(f"{SCRIPT} late-bridge-loss")
    ssh(f"{SCRIPT} blocked")
    mesh_check(existing=True)
    no_leak(tap, "Kill Switch On blocks host, old flows and both bridges across Docker restart")
    # F12 also permits explicit Disconnect while the guard is blocking.
    report = json.loads(ssh("vpn down primary --json"))["main_vpn"]
    assert report["protection"] == "default" and not report["desired_up"], report
    assert report["kill_switch"] == "on" and not report["link_up"], report
    ssh(f"{SCRIPT} controls-default 51305")
    ssh(f"{SCRIPT} late-bridge-down")
    fresh_login("manual-docker")
    mesh_check(existing=True)
    time.sleep(26)
    ssh("! ip link show vpmmain0")
    assert {0, 68, 92, 100} <= packets(tap), "Missing DNS, host or Docker default path"
    print(
        "PASS F12 manual Disconnect uses default network for host and both Docker bridges",
        flush=True,
    )

    # Restore the confirmed routes before asking Automatic Public Access
    # to revalidate them. Keep a late bridge for the subsequent boot probes.
    ssh(f"{SCRIPT} late-bridge-recovered")
    packets(tap)
    ssh("vpn up primary && vpn ready primary")
    no_leak(tap, "primary restored after temporary bridge cleanup")
    if SCENARIO != "direct-docker":
        ssh(f"{SCRIPT} late-bridge-start")
        no_leak(tap, "late bridge before boot")


def scenarios(
    vm: pexpect.spawn,
    tap: socket.socket,
    configs: tuple[bytes, ...],
    stack: ExitStack,
) -> None:
    login(vm)
    ssh(f"{SCRIPT} firewall-conflict")
    denied = json.loads(ssh("sudo -u nobody vpn autostart primary on --json", code=3))
    assert denied["schema_version"] == 1 and "message" in denied
    for index, name in enumerate((*fixtures.PROFILES, "primary")):
        port = f" --port {1080 + index}" if index < 2 else ""
        ssh(
            f"umask 077; cat >lab.conf && vpn import lab.conf {name}{port} && rm lab.conf",
            configs[index],
        )
    expect_refusal("firewall", "service_unsupported")
    ufw = os.environ.get("LAB_UFW", "active")
    if ufw not in {"active", "inactive"}:
        raise ValueError("Unexpected lab UFW mode")
    ssh(f"{SCRIPT} firewall-disabled {ufw}")
    expect_refusal("firewall", "service_unsupported")
    ssh(f"{SCRIPT} firewall-compatible")
    print(f"PASS nftables reload and unmasked service refusal (UFW {ufw})", flush=True)
    # Allow the stock Docker rate-limit interval to elapse during mesh/XRDP setup.
    baseline_at = time.monotonic() + 65
    password = secrets.token_hex(16)
    start_mesh_session(stack, password)
    if PUBLIC:
        from public_admin import scenarios as public_scenarios

        public_scenarios(vm, stack, tap, automatic=SCENARIO == "automatic-public-access")
        return
    time.sleep(max(0, baseline_at - time.monotonic()))
    ssh(f"{SCRIPT} baseline")
    assert {0, 68, 92} <= packets(tap), "Missing physical DNS, host or Docker positive control"
    print("PASS serial login, SSH, physical host/bridge, and uplink-bound LAN DNS", flush=True)
    if SCENARIO == "main-controls":
        main_controls(vm, tap)
        return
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
    mesh_check(existing=True)
    fresh_login("activation")
    ssh("vpn confirm " + applied["transaction_id"])
    ssh("vpn kill-switch primary on")
    packets(tap)
    ssh(f"{SCRIPT} firewall-check")
    ssh(f"{SCRIPT} tunnel")
    no_leak(tap, "firewall check, WireGuard DNS and old/new Docker flows across two restarts")
    if SCENARIO == "direct-docker" and not REAL:
        # Wait out Docker's stock service start limit after the tunnel checks.
        time.sleep(65)
        check_docker_disconnect(tap)
        return
    ssh("vpn autostart primary on && vpn autostart lab-a on")
    ssh("vpn up lab-a && vpn up lab-b")
    proxy_check = (
        "curl -fsS --max-time 3 --socks5-hostname 127.0.0.1:{} https://api.ipify.org/ | grep -Fx {}"
    )
    ssh(proxy_check.format(1080, "8.8.8.8"))
    ssh(proxy_check.format(1081, "1.1.1.1"))
    if SCENARIO == "direct-docker":
        check_chrome(tap, proxy_check)
        return
    ssh("sudo ip -n vpm-lab-a link delete vpm-lab-a")
    ssh(proxy_check.format(1081, "1.1.1.1"))
    wait_for(proxy_check.format(1080, "8.8.8.8") + " >/dev/null 2>/dev/null")
    endpoint = fixtures.TRANSPORT_IPS[2] + "/32"
    fixtures.ip("addr", "del", endpoint, "dev", "tap0")
    try:
        ssh("sudo ip link delete vpmmain0")
        mesh_check(existing=True)
        fresh_login("loss")
        ssh(f"{SCRIPT} link-loss")
        no_leak(tap, "admin survives link loss while host and Docker remain blocked")
    finally:
        fixtures.ip("addr", "add", endpoint, "dev", "tap0")
    try:
        # Wait without acquiring the CLI's profile lock on every poll.
        wait_for("ip link show vpmmain0 >/dev/null 2>&1", seconds=65)
        wait_for("vpn ready primary >/dev/null", seconds=25)
    except RuntimeError:
        print(ssh(f"{SCRIPT} reconnect-diagnostics"), flush=True)
        raise
    mesh_check(existing=True)
    fresh_login("reconnect")
    print("PASS bounded reconnect with separate SOCKS5 paths and mesh admin", flush=True)
    # The command must survive on the existing session, and a fresh login must work.
    added = json.loads(ssh("vpn exclude add subnet 10.0.2.0/24 --json"))
    ssh("vpn confirm " + added["transaction_id"])
    ssh("vpn exclude remove " + str(added["exclusions"][-1]["id"]))
    no_leak(tap, "SSH across overlapping Direct subnet")
    if REAL:
        check_chrome(tap, proxy_check)
    else:
        print(ssh(f"{SCRIPT} direct"), flush=True)
        observed = packets(tap)
        assert 0 in observed and len(observed) > 1, "Missing physical DNS or HTTPS traffic"
        print(
            "PASS native Direct window and cleanup in XRDP XFCE, with separate DNS and HTTPS",
            flush=True,
        )
    check_docker_disconnect(tap)
    ssh(f"{SCRIPT} arm-boot")
    endpoint = fixtures.TRANSPORT_IPS[2] + "/32"
    fixtures.ip("addr", "del", endpoint, "dev", "tap0")
    try:
        reboot(vm)
        wait_for("ip -4 route get 100.64.10.2 2>/dev/null | grep -q tailscale0")
        wait_for_xrdp()
        mesh_check()
        start_desktop(stack, password)
        wait_for(proxy_check.format(1080, "8.8.8.8") + " >/dev/null 2>/dev/null")
        ssh("! systemctl is-active --quiet vpn-manager@lab-b.service")
        ssh(f"{SCRIPT} protected")
        no_leak(tap, "confirmed guard during boot with the endpoint unavailable")
    finally:
        fixtures.ip("addr", "add", endpoint, "dev", "tap0")
    wait_for("vpn ready primary >/dev/null")
    mesh_check()
    no_leak(tap, "primary recovered after the endpoint returned")
    print("PASS opted-in boot profiles and new SSH/XRDP login through mesh", flush=True)
    ssh("vpn autostart primary off && vpn down primary")
    ssh(f"{SCRIPT} protected")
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
    vm.sendline("vpn recovery release --allow-direct && printf 'OFFLINE_%s\\n' RELEASED")
    vm.expect_exact("OFFLINE_RELEASED", timeout=40)
    ssh("sudo nft list table inet vpn_lab_external")
    ssh(f"{SCRIPT} recovered")
    ssh(f"{SCRIPT} late-bridge-recovered")
    assert {68, 92, 100} <= packets(tap), "Missing physical Docker late-bridge positive control"
    ssh(f"{SCRIPT} public-route-remove")
    start = time.monotonic()
    try:
        transaction = json.loads(ssh("vpn main primary --apply --json"))["transaction_id"]
    except RuntimeError:
        print(
            ssh(
                "ip -j -4 route show table all; ip -j -6 route show table all; "
                "ip -j -d -4 rule show; ip -j -d -6 rule show; "
                "ip -j -d link show; sudo nft list tables"
            ),
            flush=True,
        )
        raise
    unit = "vpn-manager-recovery@" + transaction
    print("CLI and SSH session ended. Waiting for the independent 180s timer.", flush=True)
    time.sleep(165)
    ssh(f"systemctl is-active {unit}.timer && sudo test -f /var/lib/vpn-manager/recovery.json")
    time.sleep(20)
    ssh(
        f"sudo journalctl -b -u {unit}.service --no-pager | grep -F 'VPN Manager: recovery completed.'"
    )
    ssh(f"{SCRIPT} recovered")
    assert 180 <= time.monotonic() - start < 240
    assert {68, 92} <= packets(tap)
    mesh_check()
    fresh_login("rollback")
    print("PASS automatic systemd rollback after CLI exit", flush=True)
    interrupted = json.loads(ssh("vpn main primary --apply --json"))["transaction_id"]
    ssh("sudo test -s /var/lib/vpn-manager/recovery.json")
    reboot(vm, expect_lan=False)
    ssh(f"{SCRIPT} recovered")
    ssh(f"vpn confirm {interrupted}", code=2)
    mesh_check()
    print("PASS reboot restored an unconfirmed transaction and rejected its old ID", flush=True)
    ssh(f"{SCRIPT} firewall-restore-disabled")
    ssh("true")
    print(f"PASS nftables restored to disabled/inactive, UFW {ufw}, fresh SSH", flush=True)
    ssh(f"{SCRIPT} uninstall")
    mesh_check()
    print(
        "PASS uninstall and reinstall preserve profiles, UFW and unrelated lab services", flush=True
    )


def main() -> None:
    assert __debug__ and os.getuid() == 0 and not fixtures.ip("route")
    assert socket.if_nameindex() == [(1, "lo")]
    uid = os.environ["SUDO_UID"]
    fixtures.ip("link", "set", "lo", "up")
    fixtures.ip("tuntap", "add", "dev", "tap0", "mode", "tap", "user", uid)
    fixtures.ip("link", "set", "tap0", "up")
    # A local route lets the test servers bind without advertising the leak
    # detector's address as another endpoint of the real Tailscale peer.
    fixtures.ip("route", "add", "local", fixtures.IP_CHECK_ADDRESS + "/32", "dev", "lo")
    for address in ("10.0.2.2/24", *(ip + "/32" for ip in fixtures.TRANSPORT_IPS)):
        fixtures.ip("addr", "add", address, "dev", "tap0")
    fixtures.ip("addr", "add", fixtures.HOST_DNS_ADDRESS + "/32", "dev", "tap0")
    configs = tuple(fixtures.make_client(index, create_profile_link=False) for index in range(3))
    with ExitStack() as stack:
        lan_dns = stack.enter_context(socketserver.UDPServer(("10.0.2.2", 53), fixtures.Resolver))
        threading.Thread(target=lan_dns.serve_forever, daemon=True).start()
        stack.callback(lan_dns.shutdown)
        physical = fixtures.start_child("peer", "host", str(LAB))
        stack.callback(fixtures.cleanup_child, physical)
        for index, name in enumerate((*fixtures.PROFILES, "primary")):
            peer = fixtures.start_child("peer", name, str(LAB), device=f"test-peer-{index}")
            stack.callback(fixtures.cleanup_child, peer)
        if not REAL:
            mesh = subprocess.Popen(
                ["/usr/bin/python3", str(Path(__file__).with_name("mesh.py")), "host"]
            )
            stack.callback(fixtures.cleanup_child, mesh)
        tap = stack.enter_context(socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3)))
        # Skip runner-to-guest transfers (including client binaries) at capture time.
        tap.setsockopt(263, 23, 1)  # SOL_PACKET, PACKET_IGNORE_OUTGOING
        # SO_RCVBUFFORCE is per socket and does not change the runner sysctls.
        tap.setsockopt(socket.SOL_SOCKET, 33, 128 * 1024 * 1024)
        tap.bind(("tap0", 0))
        tap.setblocking(False)
        vm = pexpect.spawn(
            "/usr/bin/setpriv",
            [
                "--reuid",
                uid,
                "--regid",
                os.environ["SUDO_GID"],
                "--init-groups",
                "qemu-system-x86_64",
                "-accel",
                os.environ["ACCEL"],
                "-m",
                "3072",
                "-smp",
                "2",
                "-display",
                "none",
                "-monitor",
                "none",
                "-serial",
                "stdio",
                "-drive",
                "file=guest.img,if=virtio,format=qcow2",
                "-netdev",
                "tap,id=lab,ifname=tap0,script=no,downscript=no",
                "-device",
                "virtio-net-pci,netdev=lab,mac=52:54:00:12:34:56",
            ],
            encoding="utf-8",
            codec_errors="replace",
            echo=False,
        )
        stack.callback(vm.close, force=True)
        try:
            scenarios(vm, tap, configs, stack)
        except (pexpect.TIMEOUT, pexpect.EOF):
            print(vm.before[-10000:])
            raise RuntimeError("Guest serial console did not respond") from None


if __name__ == "__main__":
    main()
