#!/bin/bash
set -euo pipefail

repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT

cat > "$scratch/systemctl" <<'SHIM'
#!/bin/bash
[[ $# == 1 && "$1" == daemon-reload ]]
SHIM
chmod 0755 "$scratch/systemctl"

unshare --user --map-root-user --mount --net --fork --propagation private \
    /bin/bash -euc '
        for mountpoint in /etc /run /var/lib /usr/local; do
            mount -t tmpfs -o mode=755 tmpfs "$mountpoint"
        done
        mount --bind "$2/systemctl" /usr/bin/systemctl
        mkdir -p /etc/systemd/system /etc/sudoers.d
        printf "%s\n" \
            "root:x:0:0:root:/root:/bin/bash" \
            "vpn-test-owner:x:1000:1000::/nonexistent:/bin/bash" \
            "vpn-manager:x:123:123::/nonexistent:/usr/sbin/nologin" > /etc/passwd
        printf "%s\n" "root:x:0:" "vpn-test-owner:x:1000:" "vpn-manager:x:123:" > /etc/group
        printf "hosts: files dns\npasswd: files\ngroup: files\n" > /etc/nsswitch.conf
        printf "nameserver 192.0.2.53\n" > /etc/resolv.conf
        ip link set lo up

        snapshot() {
            ip -j -4 route show table all
            ip -j -6 route show table all
            cat /etc/resolv.conf
            nft list ruleset
        }

        snapshot > "$2/before"
        SUDO_UID=1000 /bin/bash "$1/scripts/install.sh"
        cp /etc/vpn-manager/settings.json "$2/settings"
        printf "fixture\n" > /etc/vpn-manager/profiles/preserved
        SUDO_UID=1000 /bin/bash "$1/scripts/install.sh"
        units=/etc/systemd/system
        guard=vpn-manager-recovery-boot.service
        for manager in NetworkManager.service systemd-networkd.service; do
            test ! -L "$units/$manager.requires/$guard"
        done
        # Simulate an older enabled guard. No system service is started.
        mkdir -p "$units/network-pre.target.requires"
        ln -s "../$guard" "$units/network-pre.target.requires/$guard"
        SUDO_UID=1000 /bin/bash "$1/scripts/install.sh"
        for manager in NetworkManager.service systemd-networkd.service; do
            test "$units/$manager.requires/$guard" -ef "$units/$guard"
        done
        snapshot > "$2/after"

        cmp "$2/before" "$2/after"
        cmp "$2/settings" /etc/vpn-manager/settings.json
        grep -qx fixture /etc/vpn-manager/profiles/preserved
        test "$(stat -c %a /etc/vpn-manager/profiles)" = 700
        test "$(stat -c %a /etc/vpn-manager/settings.json)" = 600
        test "$(find /etc/systemd/system -maxdepth 1 -name "vpn-manager*.service" | wc -l)" = 5
        test -f /etc/systemd/system/vpn-manager-recovery@.timer
        test ! -L /etc/systemd/system/multi-user.target.wants/vpn-manager-recovery-boot.service
        test "$(ls -A /etc/sudoers.d)" = vpn-manager
        /usr/local/bin/vpn doctor --no-color > "$2/doctor.txt"
        grep -q WireGuard "$2/doctor.txt"
        /usr/local/bin/vpn --json --help > "$2/cli-help.json"
        python3 -c "import json,sys; assert json.load(sys.stdin)[\"schema_version\"] == 1" \
            < "$2/cli-help.json"
        systemd-analyze verify --man=no --generators=no \
            /etc/systemd/system/vpn-manager*.service /etc/systemd/system/vpn-manager*.timer
        echo "Lulus: pemasangan ulang, izin berkas, aturan sudo, unit dan snapshot jaringan."
    ' vpn-manager-test "$repo" "$scratch"
