#!/bin/bash
# Run only in the provisioned QEMU guest, through SSH or the serial console.
set -Eeuo pipefail
phase=$1
trap 'echo "Guest failure in $phase at line $LINENO (exit $?)" >&2' ERR
test "$(cat /var/lib/cloud/data/instance-id)" = vpn-lab
test -f /etc/cloud/cloud-init.disabled
guard=vpn-manager-recovery-boot.service
state=/var/lib/vpn-manager/main.json
target=93.184.215.14

probe() {
    local expected=$1 rc=0 required=0
    shift
    # Preserve ping diagnostics. An exec error or timeout is not proof of a block.
    "$@" || rc=$?
    if [[ $expected == blocked ]]; then required=1; fi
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
    conntrack -L -p icmp --orig-dst "$target" >&2
    probe "$1" docker exec canary /bin/busybox sh -c '
        echo "BusyBox ping PID $$" >&2
        exec /bin/busybox ping -c 1 -W 1 -s 64 "$1"
    ' probe "$target"
}

case "$1" in
    baseline)
        systemctl is-active --quiet "$guard"
        systemctl is-active --quiet systemd-resolved
        docker run -d --restart always --name canary --network bridge vpn-lab:local \
            /bin/busybox sh -c 'while :; do /bin/busybox ping -s 64 -c 1 -W 1 93.184.215.14; /bin/busybox sleep 1; done' >/dev/null
        paths open "$1"
        ;;
    tunnel)
        systemctl is-active --quiet systemd-resolved
        resolvectl flush-caches
        resolvectl query --type=A --cache=no api.ipify.org | grep -F "$target"
        test "$(curl -4fsS --max-time 6 https://api.ipify.org/)" = 8.8.4.4
        paths open tunnel
        for attempt in 1 2 3; do
            systemctl restart docker
            paths open "tunnel after Docker restart $attempt"
        done
        ;;
    blocked)
        paths blocked disconnected
        systemctl restart docker
        paths blocked "disconnected after Docker restart"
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
        cat >/etc/systemd/system/lab-probe.service <<'UNIT'
[Unit]
DefaultDependencies=no
After=local-fs.target
Before=network-pre.target systemd-networkd.service
Conflicts=shutdown.target
Before=shutdown.target
[Service]
ExecStart=/bin/bash -c 'while :; do ping -s 40 -c 1 -W 1 93.184.215.14; sleep 0.1; done'
StandardOutput=null
StandardError=null
[Install]
WantedBy=sysinit.target
UNIT
        systemctl enable lab-probe.service
        ;;
    protected)
        systemctl is-active --quiet "$guard"
        systemctl is-active --quiet lab-probe
        ready=$(systemctl show -p ActiveEnterTimestampMonotonic --value "$guard")
        start=$(systemctl show -p ExecMainStartTimestampMonotonic --value systemd-networkd)
        test "$ready" -gt 0 && test "$ready" -le "$start" || exit 1
        nft list table inet vpn_manager_main >/dev/null
        paths blocked "$1"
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
        test -z "$(ip rule show | grep 51842 || true)"
        paths open "$1"
        ;;
    *) exit 2 ;;
esac
