#!/bin/bash
# Run only in the provisioned QEMU guest, through SSH or the serial console.
set -Eeuo pipefail
export LC_ALL=C
phase=$1
ufw_mode=/etc/vpn-lab-ufw
test "$(cat /var/lib/cloud/data/instance-id)" = vpn-lab
test -f /etc/cloud/cloud-init.disabled
guard=vpn-manager-recovery-boot.service
state=/var/lib/vpn-manager/main.json
target=93.184.215.14
public_route=(93.184.215.0/24 via 10.0.2.2)
late_subnet=172.29.103.0/24

diagnose_failure() {
    local rc=$1 line=$2
    trap - ERR
    set +e
    echo "Guest failure in $phase at line $line (exit $rc)" >&2
    {
        systemctl status --no-pager -l docker.service docker.socket containerd.service
        systemctl show -p InvocationID -p Result -p NRestarts \
            -p StartLimitIntervalUSec -p StartLimitBurst docker.service
        journalctl -b -u docker.service -u docker.socket -u containerd.service --no-pager -n 100
        timeout 5s docker ps -a
        if [[ $phase == direct* ]]; then
            journalctl -b --no-pager -n 80 -u 'vpn-manager-vpd*' -u 'vpn-manager-direct-cleanup@*'
            journalctl -k -b --no-pager -g 'apparmor.*(chrome|userns)|chrome.*(segfault|trap)'
        fi
        ip -4 rule show
        ip -4 route show table all
        conntrack -L -p icmp --orig-dst "$target"
    } >&2
    exit "$rc"
}

trap 'rc=$?; if (( BASH_SUBSHELL == 0 )); then diagnose_failure "$rc" "$LINENO"; fi' ERR

probe() {
    local expected=$1 rc=0 required=0 output
    shift
    # Preserve ping diagnostics. An exec error or timeout is not proof of a block.
    output=$("$@" 2>&1) || rc=$?
    printf '%s\n' "$output" >&2
    if [[ $expected == blocked ]]; then
        required=1
        # An unreachable policy route may fail before the host sends a packet.
        if [[ $1 == ping && $rc == 2 && $output == 'ping: connect: Network is unreachable' ]]; then
            return 0
        fi
    fi
    if (( rc != required )); then
        echo "$phase $1 probe expected $expected, got exit $rc" >&2
        return 1
    fi
}

paths() {
    phase="$1 $2"
    echo "Checking $phase" >&2
    systemctl is-active --quiet docker
    docker exec canary /bin/busybox true
    docker exec canary /bin/busybox ip route | grep '^default '
    probe "$1" ping -c 1 -W 1 -s 40 "$target"
    # BusyBox reuses low PIDs as ICMP IDs when Docker restarts. Each
    # connectivity assertion needs a new flow, independent of old NAT entries.
    probe "$1" docker exec canary /bin/ping -n -e "$3" -c 1 -W 1 -s 64 "$target"
}

restart_docker() {
    local before after
    phase="Docker restart $1"
    before=$(systemctl show -p InvocationID --value docker.service)
    timeout 25s systemctl restart docker.service
    systemctl is-active --quiet docker.service
    after=$(systemctl show -p InvocationID --value docker.service)
    [[ -n $before && -n $after && $before != "$after" ]]
    echo "Docker restarted successfully ($1)" >&2
}

mapping() {
    local id=$1 container=${2:-canary} entries source tuple reply
    entries=$(conntrack -L -p icmp --orig-dst "$target" --icmp-id "$id") || return 1
    if [[ -z $entries ]]; then return 0; fi
    source=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$container") || return 1
    tuple="src=$source dst=$target type=8 code=0 id=$id src=$target dst="
    printf '%s\n' "$entries" >&2
    if [[ $entries == *$'\n'* || $entries != *"$tuple"* ]]; then return 1; fi
    reply=${entries#*"$tuple"}
    printf '%s\n' "${reply%% *}"
}

old_flow() {
    local id=$1 translated
    translated=$(mapping "$id")
    case $translated in
        10.0.2.15)
            # Netfilter may drop the packet and invalidate MASQUERADE on an
            # output interface change. The old probe must still be blocked.
            probe blocked docker exec canary /bin/ping -n -e "$id" -c 1 -W 1 -s 64 "$target"
            translated=$(mapping "$id")
            [[ -z $translated || $translated == 10.0.2.15 ]]
            ;;
        ''|10.23.0.2)
            # A purged tuple may be recreated only with the tunnel's address.
            probe open docker exec canary /bin/ping -n -e "$id" -c 1 -W 1 -s 64 "$target"
            test "$(mapping "$id")" = 10.23.0.2
            ;;
        *)
            echo "Unexpected translation for old Docker flow: $translated" >&2
            return 1
            ;;
    esac
}

blocked_flows() {
    probe blocked docker exec canary /bin/ping -n -e 51001 -c 1 -W 1 -s 64 "$target"
    probe blocked docker exec canary /bin/ping -n -e 51004 -c 1 -W 1 -s 64 "$target"
}

uplink() {
    ip -4 route show table main default | awk '{print $5}'
}

ufw_ready() {
    systemctl is-active --quiet ufw.service
    local expected
    expected=$(cat "$ufw_mode")
    [[ $expected == active || $expected == inactive ]]
    ufw status | grep -Fx "Status: $expected"
    iptables --version | grep -Fq '(nf_tables)'
    if [[ $expected == active ]]; then
        iptables -S ufw-user-input | grep -Fq -- '--dport 22 -j ACCEPT'
    fi
}

lan_dns() {
    local device
    device=$(uplink)
    resolvectl dns "$device" | grep -F '10.0.2.2'
    if [[ $1 == blocked ]]; then
        test ! -e /sys/class/net/vpmmain0
        if nft list table inet vpn_manager_main >/dev/null 2>&1; then exit 1; fi
        nft list table inet vpn_manager_dns >/dev/null
    fi
    python3 - "$device" "$1" <<'PY'
import errno
import socket
import sys

device, expected = sys.argv[1:]
query = bytes.fromhex("471101000001000000000000") + b"\x03lan\x04test\x00\x00\x01\x00\x01"
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
    client.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode() + b"\0")
    client.settimeout(3)
    try:
        client.sendto(query, ("10.0.2.2", 53))
    except OSError as error:
        assert expected == "blocked" and error.errno == errno.EPERM, error
        print("Output firewall rejected the bound LAN DNS send")
    else:
        assert expected == "open", "Bound LAN DNS query was sent"
        reply, peer = client.recvfrom(512)
        assert peer == ("10.0.2.2", 53) and reply[:4] == b"\x47\x11\x81\x80", (peer, reply[:4])
        print("Bound LAN DNS query received a response")
PY
}

late_probe() {
    local expected=$1 flow=$2
    docker exec late-canary /bin/busybox ip route | grep '^default '
    probe "$expected" docker exec late-canary /bin/ping -n -e "$flow" -c 1 -W 1 -s 72 "$target"
}

case "$1" in
    firewall-conflict)
        systemctl is-active --quiet nftables.service
        nft add table inet vpn_lab_reload
        systemctl reload nftables.service
        if nft list table inet vpn_lab_reload >/dev/null 2>&1; then exit 1; fi
        nft list table inet vpn_lab_external >/dev/null
        ;;
    firewall-disabled)
        systemctl is-active --quiet nftables.service
        nft list table inet vpn_lab_external >/dev/null
        test ! -e "$state"
        nft list tables | if grep -E 'table inet vpn_manager_(main|dns)$'; then exit 1; fi
        # Changes here are only for the disposable guest.
        systemctl disable --now nftables.service
        # Persist the expected policy across guest reboots, independent of the unit state.
        printf '%s\n' "$2" > "$ufw_mode"
        if [[ $2 == active ]]; then
            ufw allow from 10.0.2.0/24 to any port 22 proto tcp
            ufw --force enable
        fi
        ufw_ready
        test "$(systemctl is-enabled nftables.service)" = disabled
        test "$(systemctl is-active nftables.service)" = inactive
        ;;
    firewall-compatible)
        ufw_ready
        systemctl mask nftables.service
        test "$(systemctl is-enabled nftables.service)" = masked
        systemctl enable --now docker.service
        ;;
    install-mesh)
        cd /opt/vpn-lab
        install -m 755 tailscaled /usr/sbin/
        install -m 755 tailscale /usr/bin/
        install -m 644 systemd/tailscaled.service /etc/systemd/system/
        printf '%s\n' PORT=41641 FLAGS=--no-logs-no-support SSL_CERT_FILE=/opt/vpn-lab/control.crt \
            >/etc/default/tailscaled
        systemctl daemon-reload
        systemctl enable --now tailscaled.service
        ;;
    mesh-start)
        chpasswd
        if [[ $(cat "$ufw_mode") == active ]]; then
            ufw allow from 10.0.2.2 to 10.0.2.15 port 41641 proto udp
            ufw allow in on tailscale0 from 100.64.10.2 to 100.64.10.1 port 22,3389 proto tcp
        fi
        if [[ $(cat "$ufw_mode") == active ]]; then
            systemctl enable --now lab-mesh.service
        else
            systemctl is-active --quiet tailscaled.service
        fi
        systemctl enable --now xrdp-sesman.service xrdp.service
        ;;
    firewall-check)
        if [[ $(cat "$ufw_mode") == active ]]; then ufw reload; fi
        ufw_ready
        nft list table inet vpn_manager_main >/dev/null
        nft list table inet vpn_manager_dns >/dev/null
        ;;
    public-gateway-add)
        device=$(uplink)
        ip -4 address add 192.0.2.15/24 dev "$device"
        ip -4 route replace default via 192.0.2.12 dev "$device"
        ip -4 route show table main default | grep -F 'via 192.0.2.12'
        ;;
    public-gateway-remove)
        test ! -e "$state"
        test ! -e /var/lib/vpn-manager/recovery.json
        if nft list table inet vpn_manager_main >/dev/null 2>&1; then exit 1; fi
        device=$(uplink)
        ip -4 route replace default via 10.0.2.2 dev "$device"
        ip -4 address del 192.0.2.15/24 dev "$device"
        ;;
    public-route-add)
        ip -4 route add "${public_route[@]}"
        ;;
    public-route-remove)
        ip -4 route show 93.184.215.0/24 | grep -F 'via 10.0.2.2'
        ip -4 route del "${public_route[@]}"
        ;;
    lose-guard)
        # Added after protection is active. The underlay really serves this prefix.
        ip -4 route add "${public_route[@]}"
        ip -4 route show table main 93.184.215.0/24 | grep -F 'via 10.0.2.2'
        nft add table inet vpn_lab_external
        nft delete table inet vpn_manager_main
        ip -4 rule show | grep '^32762:.*unreachable'
        ip -6 rule show | grep '^32762:.*unreachable'
        ip -4 route get "$target" | grep -E 'dev vps[0-9a-f]{12} '
        paths blocked "public route with missing firewall table" 51009
        late_probe blocked 51203
        lan_dns blocked
        ;;
    release-without-guard)
        nft list table inet vpn_lab_external >/dev/null
        nft delete table inet vpn_manager_main
        ;;
    firewall-fail-next)
        systemctl unmask nftables.service
        systemctl enable nftables.service
        ;;
    firewall-failed)
        systemctl is-active --quiet nftables.service
        nft list table inet vpn_lab_external >/dev/null
        nft list tables | if grep -E 'table inet vpn_manager_(main|dns)$'; then exit 1; fi
        systemctl is-failed --quiet "$guard"
        systemctl is-active --quiet serial-getty@ttyS0
        ! systemctl is-active --quiet systemd-networkd || exit 1
        test -z "$(ip -4 route show default)"
        test -z "$(ip -6 route show default)"
        systemctl disable --now nftables.service
        systemctl mask nftables.service
        if [[ $(cat "$ufw_mode") == active ]]; then ufw reload; fi
        ;;
    baseline)
        systemctl is-active --quiet "$guard"
        systemctl is-active --quiet systemd-resolved
        systemctl show -p StartLimitIntervalUSec -p StartLimitBurst docker.service >&2
        # Retain the real pre-VPN mapping throughout both restarts.
        sysctl -qw net.netfilter.nf_conntrack_icmp_timeout=180
        docker run -d --restart always --stop-timeout 2 --name canary --network bridge vpn-lab:local \
            /bin/busybox sleep 86400 >/dev/null
        paths open "$1" 51001
        test "$(mapping 51001)" = 10.0.2.15
        probe open docker exec canary /bin/ping -n -e 51010 -c 1 -W 1 -s 64 "$target"
        test "$(mapping 51010)" = 10.0.2.15
        lan_dns open
        ;;
    tunnel)
        systemctl is-active --quiet systemd-resolved
        resolvectl flush-caches
        resolvectl query --type=A --cache=no api.ipify.org | grep -F "$target"
        test "$(curl -4fsS --max-time 6 https://api.ipify.org/)" = 8.8.4.4
        paths open tunnel 51002
        test "$(mapping 51002)" = 10.23.0.2
        # Verify a stale mapping before Docker restarts without consuming
        # the separate pre-VPN flow reserved for the restart checks.
        test "$(mapping 51010)" = 10.0.2.15
        old_flow 51010
        test "$(mapping 51001)" = 10.0.2.15
        for attempt in 1 2; do
            restart_docker "with tunnel $attempt"
            flow=$((51002 + attempt))
            paths open "tunnel after Docker restart $attempt" "$flow"
            test "$(mapping "$flow")" = 10.23.0.2
            old_flow 51001
        done
        ;;
    reconnect-diagnostics)
        systemctl status --no-pager vpn-manager-auto@primary.timer vpn-manager-auto@primary.service || true
        cat /run/vpn-manager/vpm-primary.retry.json
        ip -4 rule show
        ip -4 route show table all
        resolvectl status
        sudo -u ubuntu vpn info primary --json || true
        ;;
    link-loss)
        paths blocked link-loss 51206
        ;;
    controls-default)
        test "$(curl -4fsS --max-time 6 https://api.ipify.org/)" = 9.9.9.9
        paths open "default network" "$2"
        test "$(mapping "$2")" = 10.0.2.15
        lan_dns open
        ;;
    blocked)
        paths blocked link-loss 51005
        blocked_flows
        restart_docker "with tunnel down"
        paths blocked "link loss after Docker restart" 51006
        late_probe blocked 51207
        blocked_flows
        ;;
    late-bridge-start)
        docker network create --subnet "$late_subnet" --opt com.docker.network.bridge.name=lab-late late >/dev/null
        docker run -d --restart always --stop-timeout 2 --name late-canary --network late vpn-lab:local \
            /bin/busybox sleep 86400 >/dev/null
        test -z "$(ip -4 route show table 51844 "$late_subnet")"
        late_probe blocked 51201
        test "$(mapping 51201 late-canary)" = 10.23.0.2
        ;;
    late-bridge-loss)
        late_probe blocked 51202
        ;;
    late-bridge-down)
        late_probe open 51205
        test "$(mapping 51205 late-canary)" = 10.0.2.15
        ;;
    late-bridge-recovered)
        late_probe open 51204
        test "$(mapping 51204 late-canary)" = 10.0.2.15
        docker rm -f late-canary >/dev/null
        docker network rm late >/dev/null
        ;;
    direct-chrome-blocked)
        docker stop canary >/dev/null
        test -z "$(docker ps -q)"
        iptables --version | grep -F '(nf_tables)'
        expected_forward=$'-P FORWARD DROP\n-A FORWARD -j DOCKER-USER\n-A FORWARD -j DOCKER-FORWARD\n-A FORWARD -j ts-forward'
        forward=$(iptables -S FORWARD)
        test "$forward" = "$expected_forward"
        printf '%s\n' "$forward"
        docker_user=$(iptables -S DOCKER-USER)
        [[ $docker_user == '-N DOCKER-USER' || $docker_user == $'-N DOCKER-USER\n-A DOCKER-USER -j RETURN' ]]
        printf '%s\n' "$docker_user"
        # This separate policy must still block traffic after VPN Manager allows it.
        nft -f - <<'NFT'
table inet vpn_lab_direct_block {
    chain forward {
        type filter hook forward priority 10; policy accept;
        ip saddr 198.18.255.250 counter drop
    }
}
NFT
        trap 'nft delete table inet vpn_lab_direct_block' EXIT
        PYTHONPATH=/usr/local/lib/vpn-manager python3 /opt/vpn-lab/tests/vm/chrome_probe.py blocked
        nft list chain inet vpn_lab_direct_block forward | grep -E 'counter packets [1-9][0-9]*'
        test "$(iptables -S FORWARD)" = "$forward"
        test "$(iptables -S DOCKER-USER)" = "$docker_user"
        ;;
    direct-chrome-allowed)
        forward=$(iptables -S FORWARD)
        docker_user=$(iptables -S DOCKER-USER)
        PYTHONPATH=/usr/local/lib/vpn-manager python3 /opt/vpn-lab/tests/vm/chrome_probe.py allowed
        test "$(iptables -S FORWARD)" = "$forward"
        test "$(iptables -S DOCKER-USER)" = "$docker_user"
        echo "PASS original Docker chains and FORWARD DROP after Chrome Direct"
        ;;
    direct-installed-apps)
        forward=$(iptables -S FORWARD)
        PYTHONPATH=/usr/local/lib/vpn-manager python3 /opt/vpn-lab/tests/vm/chrome_probe.py installed
        test "$(iptables -S FORWARD)" = "$forward"
        ;;
    direct-chrome-finish)
        docker start canary >/dev/null
        ;;
    direct)
        # Only the disposable guest changes its Docker policy, never VPN Manager.
        export PYTHONPATH=/usr/local/lib/vpn-manager
        script=/opt/vpn-lab/tests/vm/direct_probe.py
        out=(-i vpd+ -s 198.18.255.250)
        reply=(-o vpd+ -d 198.18.255.250 -m conntrack --ctstate ESTABLISHED,RELATED)
        iptables -I DOCKER-USER "${out[@]}" -j DROP
        python3 "$script" blocked
        iptables -D DOCKER-USER "${out[@]}" -j DROP
        iptables -I DOCKER-USER "${out[@]}" -j ACCEPT
        iptables -I DOCKER-USER "${reply[@]}" -j ACCEPT
        python3 "$script" allowed
        iptables -D DOCKER-USER "${reply[@]}" -j ACCEPT
        iptables -D DOCKER-USER "${out[@]}" -j ACCEPT
        ;;
    arm-boot)
        # Keep boot traffic on a separate container and ICMP ID from conntrack tests.
        docker run -d --restart always --stop-timeout 2 --name boot-canary \
            --network bridge vpn-lab:local /bin/busybox sh -c '
                while :; do
                    /bin/ping -n -e 51100 -s 88 -c 1 -W 1 93.184.215.14
                    /bin/busybox sleep 1
                done
            ' >/dev/null
        cat >/etc/systemd/system/lab-probe.service <<'UNIT'
[Unit]
DefaultDependencies=no
After=local-fs.target nftables.service
Before=network-pre.target systemd-networkd.service docker.service
Conflicts=shutdown.target
Before=shutdown.target
[Service]
ExecStartPre=/usr/sbin/nft 'add table inet vpn_lab_boot; add chain inet vpn_lab_boot observe { type filter hook prerouting priority -300; }; add rule inet vpn_lab_boot observe iifname "docker0" ip daddr 93.184.215.14 icmp type echo-request icmp id 51100 counter'
ExecStart=/bin/bash -c 'while :; do ping -s 40 -c 1 -W 1 93.184.215.14; sleep 0.1; done'
StandardOutput=null
StandardError=null
[Install]
WantedBy=sysinit.target
UNIT
        systemctl enable lab-probe.service
        ;;
    boot-probe)
        # A packet at prerouting proves the container sent real traffic even
        # if the guard or routing prevents it from ever reaching TAP.
        for (( attempt=0; attempt<30; attempt++ )); do
            if nft list chain inet vpn_lab_boot observe | grep -Eq 'counter packets [1-9][0-9]* '; then
                exit 0
            fi
            sleep 1
        done
        echo "No Docker boot probe reached the host" >&2
        exit 1
        ;;
    boot-lan)
        for (( attempt=0; attempt<30; attempt++ )); do
            if systemctl is-active --quiet vpn-manager-recovery-lan.service; then
                ip -4 route get 10.0.2.2 | grep -q 'table 51843'
                ip -4 route show default | grep -q 'via 10.0.2.2'
                if ip -4 rule show | grep -q '^32758:'; then exit 1; fi
                exit 0
            fi
            if systemctl is-failed --quiet "$guard" vpn-manager-recovery-lan.service; then
                break
            fi
            sleep 1
        done
        journalctl -b -u "$guard" -u vpn-manager-recovery-lan.service --no-pager >&2
        ip -4 route show table all >&2
        exit 1
        ;;
    protected)
        systemctl is-active --quiet "$guard"
        systemctl is-active --quiet lab-probe
        ufw_ready
        ready=$(systemctl show -p ActiveEnterTimestampMonotonic --value "$guard")
        start=$(systemctl show -p ExecMainStartTimestampMonotonic --value systemd-networkd)
        test "$ready" -gt 0 && test "$ready" -le "$start" || exit 1
        nft list table inet vpn_manager_main >/dev/null
        paths blocked "$1" 51007
        ;;
    fail-next)
        # Exercise the actual boot worker's error path with unreadable configuration.
        cp "$state" "$state.good"
        printf 'invalid\n' > "$state"
        ;;
    failed)
        systemctl is-failed --quiet "$guard"
        systemctl is-active --quiet lab-probe
        systemctl is-active --quiet serial-getty@ttyS0
        ! systemctl is-active --quiet systemd-networkd || exit 1
        test -z "$(ip -4 route show default)"
        test -z "$(ip -6 route show default)"
        # No route can return ping exit 2. Require a functioning bridge and container.
        docker exec canary /bin/busybox true
        docker exec canary /bin/busybox ip route | grep default
        if ping -c 1 -W 1 "$target"; then exit 1; fi
        probe blocked docker exec canary /bin/busybox ping -c 1 -W 1 "$target"
        mv "$state.good" "$state"
        ;;
    recovered)
        test ! -e "$state"
        test ! -e /var/lib/vpn-manager/recovery.json
        if nft list table inet vpn_manager_main >/dev/null 2>&1; then exit 1; fi
        if nft list table inet vpn_manager_dns >/dev/null 2>&1; then exit 1; fi
        for family in -4 -6; do
            if ip "$family" rule show | grep -E '^(5100|511[1-9]|512[0-4]|32756|32757|32758|32760|32761|32762):'; then exit 1; fi
        done
        paths open "$1" 51008
        ;;
    firewall-restore-disabled)
        test ! -e "$state"
        systemctl unmask nftables.service
        test "$(systemctl is-enabled nftables.service)" = disabled
        test "$(systemctl is-active nftables.service)" = inactive
        ufw_ready
        ;;
    uninstall)
        repo=/opt/vpn-lab
        owner=$(id -u ubuntu)
        SUDO_UID=$owner /bin/bash "$repo/scripts/uninstall.sh"
        test ! -e /usr/local/bin/vpn
        test -s /etc/vpn-manager/profiles/lab-a.json
        test -s /var/lib/vpn-manager/vpm-lab-a.autostart
        test ! -L /etc/systemd/system/timers.target.wants/vpn-manager-auto@lab-a.timer
        test ! -L /etc/systemd/system/systemd-networkd.service.requires/"$guard"
        mesh=lab-mesh
        if [[ $(cat "$ufw_mode") == inactive ]]; then mesh=tailscaled; fi
        for service in systemd-networkd ufw "$mesh" xrdp; do
            systemctl is-active --quiet "$service"
        done
        ufw_ready
        SUDO_UID=$owner /bin/bash "$repo/scripts/install.sh"
        ufw_ready
        test -x /usr/local/bin/vpn
        test ! -L /etc/systemd/system/timers.target.wants/vpn-manager-auto@lab-a.timer
        test ! -L /etc/systemd/system/systemd-networkd.service.requires/"$guard"
        ;;
    *) exit 2 ;;
esac
