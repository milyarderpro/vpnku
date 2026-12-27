#!/bin/bash
set -euo pipefail

repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT

cat > "$scratch/systemctl" <<'SHIM'
#!/bin/bash
if [[ $# == 1 && "$1" == daemon-reload ]]; then
    printf '%s\n' "$1" >>/run/systemctl.log
elif [[ $1 == list-units || $1 == stop || $1 == disable ]]; then
    printf '%s\n' "$*" >>/run/systemctl.log
elif [[ $1 == start || $1 == enable ]]; then
    printf '%s\n' "$*" >>/run/systemctl.log
    exit 1
elif [[ "$*" == "show --property=RequiredBy,BoundBy,ConsistsOf,PropagatesStopTo --value vpn-manager-recovery-boot.service" ]]; then
    printf "%s\n" "${VPN_TEST_GUARD_DEPENDENTS:-}"
elif [[ "$*" == "show --property=LoadState,ActiveState,UnitFileState nftables.service" ]]; then
    cat /run/nftables.state
else
    exit 1
fi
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
        ip link add uplink type veth peer name gateway
        ip link set uplink up
        ip link set gateway up
        ip -4 addr add 10.0.2.15/24 dev uplink
        ip -4 addr add 192.0.2.15/24 dev uplink
        ip -4 route add default via 10.0.2.2 dev uplink

        snapshot() {
            ip -j -4 route show table all
            ip -j -6 route show table all
            cat /etc/resolv.conf
            nft list ruleset
        }

        # Compare a settled baseline. IPv6 duplicate address detection can
        # finish between the two snapshots after the virtual uplink comes up.
        timeout 10s bash -c "while ip -6 addr show tentative | grep -q tentative; do sleep 0.1; done"
        snapshot > "$2/before"
        SUDO_UID=1000 /bin/bash "$1/scripts/install.sh"
        test ! -e /var/lib/vpn-manager/main.json
        app=/usr/local/lib/vpn-manager
        cmp "$1/docs/install.sh" "$app/install.sh"
        cmp "$1/scripts/uninstall.sh" "$app/uninstall.sh"
        for module in "$1"/src/vpn_manager/menu*.py; do
            cmp "$module" "$app/vpn_manager/${module##*/}"
        done
        menu_code=0
        /usr/local/bin/vpn menu --json > "$2/menu.json" || menu_code=$?
        test "$menu_code" = 2
        /usr/bin/python3 -c "import json, sys; assert json.load(open(sys.argv[1])) == {
            \"schema_version\": 1, \"message\": \"Run vpn menu in a terminal without --json.\"}" "$2/menu.json"
        cp /etc/vpn-manager/settings.json "$2/settings"
        confirmation_key=/var/lib/vpn-manager/profile-confirmation.key
        test "$(stat -c %a:%u "$confirmation_key")" = 600:0
        cp -p "$confirmation_key" "$2/confirmation-key"
        SUDO_UID=1000 /usr/local/libexec/vpn-manager-admin public-access show > "$2/public-access.json"
        python3 -c "import json,sys; assert json.load(sys.stdin)[\"public_access\"] == \"automatic\"" < "$2/public-access.json"
        rules=/var/lib/vpn-manager/exclusions.json
        echo "{\"next_id\":3,\"rules\":[{\"id\":1,\"type\":\"app\",\"target\":\"editor.desktop\",\"enabled\":true},{\"id\":2,\"type\":\"app\",\"target\":\"chrome\",\"enabled\":false}]}" > "$rules"
        cp "$rules" "$2/old-rules"
        printf "fixture\n" > /etc/vpn-manager/profiles/preserved
        printf "%s\n" LoadState=loaded ActiveState=inactive UnitFileState=disabled > /run/nftables.state
        SUDO_UID=1000 /bin/bash "$1/scripts/install.sh"
        units=/etc/systemd/system
        guard=vpn-manager-recovery-boot.service
        for manager in NetworkManager.service systemd-networkd.service; do
            test ! -L "$units/$manager.requires/$guard"
        done
        # Simulate an older enabled guard. No system service is started.
        mkdir -p "$units/network-pre.target.requires"
        ln -s "../$guard" "$units/network-pre.target.requires/$guard"
        # Persisted main state from an older installation. Both the old
        # worker and the enabled boot guard must survive a rejected upgrade.
        printf "%s\n" "{\"profile\":\"primary\",\"token\":\"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\",\"endpoint\":\"198.51.100.1\",\"guard\":{\"uplinks\":[\"uplink\"],\"local\":[[\"uplink\",\"10.0.2.0/24\"]],\"tailscale\":false,\"ipv6\":false}}" \
            > /var/lib/vpn-manager/main.json
        cp /var/lib/vpn-manager/main.json "$2/main.json"
        python3 - <<"PYTHON"
import json
import subprocess
from pathlib import Path

profiles = Path("/etc/vpn-manager/profiles")
private = subprocess.check_output(["wg", "genkey"], text=True).strip()
peer = subprocess.check_output(["wg", "pubkey"], input=private + "\n", text=True).strip()
wireguard = (
    f"[Interface]\nPrivateKey = {private}\nAddress = 10.8.0.2/32\nDNS = 10.8.0.1\n"
    f"[Peer]\nPublicKey = {peer}\nAllowedIPs = 0.0.0.0/0\nEndpoint = 198.51.100.1:51820\n"
)
for name, port in (("primary", None), ("legacy", 1081)):
    path = profiles / f"{name}.json"
    path.write_text(json.dumps(dict(wireguard=wireguard, port=port, label="Legacy")))
    path.chmod(0o600)
PYTHON
        printf "\"main\"\n" > /var/lib/vpn-manager/vpm-primary.autostart
        printf "\"profile\"\n" > /var/lib/vpn-manager/vpm-legacy.autostart
        grep -q PrivateKey /etc/vpn-manager/profiles/legacy.json
        printf "# old worker\n" >> /usr/local/libexec/vpn-manager-worker
        printf "# old guard\n" >> "$units/$guard"
        files=(/usr/local/bin/vpn /usr/local/libexec/vpn-manager-worker
               "$units/$guard" /etc/sudoers.d/vpn-manager /var/lib/vpn-manager/main.json)
        sha256sum "${files[@]}" > "$2/installed"
        cp /run/systemctl.log "$2/systemctl.log"
        printf "%s\n" LoadState=loaded ActiveState=inactive UnitFileState=disabled > /run/nftables.state
        rc=0
        SUDO_UID=1000 /bin/bash "$1/scripts/install.sh" > "$2/refusal" 2>&1 || rc=$?
        test "$rc" -eq 1
        grep -q "Upgrade blocked.*nftables.service" "$2/refusal"
        sha256sum -c "$2/installed"
        cmp "$2/systemctl.log" /run/systemctl.log
        for manager in NetworkManager.service systemd-networkd.service; do
            test ! -L "$units/$manager.requires/$guard"
        done
        printf "%s\n" LoadState=masked ActiveState=inactive UnitFileState=masked > /run/nftables.state
        ip -4 route replace default via 192.0.2.2 dev uplink
        snapshot > "$2/public-gateway"
        rc=0
        SUDO_UID=1000 /bin/bash "$1/scripts/install.sh" > "$2/refusal" 2>&1 || rc=$?
        test "$rc" -eq 1
        grep -q "Upgrade blocked.*default gateway" "$2/refusal"
        sha256sum -c "$2/installed"
        cmp "$2/systemctl.log" /run/systemctl.log
        for manager in NetworkManager.service systemd-networkd.service; do
            test ! -L "$units/$manager.requires/$guard"
        done
        snapshot | cmp "$2/public-gateway"
        ip -4 route replace default via 10.0.2.2 dev uplink
        SUDO_UID=1000 /bin/bash "$1/scripts/install.sh"
        cmp "$1/scripts/vpn-manager-worker" /usr/local/libexec/vpn-manager-worker
        cmp "$1/systemd/$guard" "$units/$guard"
        cmp "$2/main.json" /var/lib/vpn-manager/main.json
        assert_switch() {
            SUDO_UID=1000 /usr/local/libexec/vpn-manager-admin kill-switch primary status --json |
                python3 -c "import json,sys; report=json.load(sys.stdin); assert report[\"schema_version\"] == 1 and report[\"main_vpn\"][\"kill_switch\"] == sys.argv[1]" "$1"
        }
        assert_switch on
        test "$(stat -c %a /etc/vpn-manager/profiles/keys)" = 700
        key_files=(/etc/vpn-manager/profiles/keys/*.key)
        test "${#key_files[@]}" -eq 1
        test "$(stat -c %a:%u "${key_files[0]}")" = 600:0
        ! grep -q PrivateKey /etc/vpn-manager/profiles/{legacy,primary}.json
        sha256sum /etc/vpn-manager/profiles/{legacy,primary}.json "${key_files[0]}" > "$2/migrated"
        SUDO_UID=1000 /bin/bash "$1/scripts/install.sh"
        sha256sum --check --status "$2/migrated"
        grep -qx "\"main\"" /var/lib/vpn-manager/vpm-primary.autostart
        grep -qx "\"profile\"" /var/lib/vpn-manager/vpm-legacy.autostart
        SUDO_UID=1000 /usr/local/libexec/vpn-manager-admin keys list | python3 -c \
            "import json,sys; key, = json.load(sys.stdin)[\"keys\"]; assert key[\"profiles\"] == [\"legacy\", \"primary\"]"
        SUDO_UID=1000 /usr/local/libexec/vpn-manager-admin list --json | python3 -c \
            "import json,sys; assert {p[\"profile\"]:p[\"proxy_port\"] for p in json.load(sys.stdin)[\"profiles\"]} == {\"legacy\":1081, \"primary\":None}"
        for manager in NetworkManager.service systemd-networkd.service; do
            test "$units/$manager.requires/$guard" -ef "$units/$guard"
        done
        for mode in on off; do
            python3 -c "import json,sys; state=json.load(open(sys.argv[1])); state[\"kill_switch\"]=sys.argv[2] == \"on\"; json.dump(state, sys.stdout)" \
                "$2/main.json" "$mode" > "$2/main-$mode.json"
            cp "$2/main-$mode.json" /var/lib/vpn-manager/main.json
            SUDO_UID=1000 /bin/bash "$1/scripts/install.sh"
            cmp "$2/main-$mode.json" /var/lib/vpn-manager/main.json
            assert_switch "$mode"
            snapshot | cmp "$2/before"
        done
        echo "PASS Upgrade preserves saved Kill Switch On and Off and legacy On without rewriting main state."
        snapshot > "$2/after"

        cmp "$2/before" "$2/after"
        cmp "$2/settings" /etc/vpn-manager/settings.json
        cmp -s "$2/confirmation-key" "$confirmation_key"
        cmp "$2/old-rules" "$rules"
        SUDO_UID=1000 /usr/local/libexec/vpn-manager-admin exclude list | grep -q editor.desktop
        rm "$rules"
        grep -qx fixture /etc/vpn-manager/profiles/preserved
        test "$(stat -c %a /etc/vpn-manager/profiles)" = 700
        test "$(stat -c %a /etc/vpn-manager/settings.json)" = 600
        test "$(find /etc/systemd/system -maxdepth 1 -name "vpn-manager*.service" | wc -l)" = 8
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
        test -f /etc/systemd/system/vpn-manager-auto@.timer
        ! grep -Eq "^(start|enable) " /run/systemctl.log
        rc=0
        SUDO_UID=1000 /bin/bash "$1/scripts/uninstall.sh" > "$2/uninstall-refusal" 2>&1 || rc=$?
        test "$rc" -eq 1
        grep -q "Release main protection" "$2/uninstall-refusal"
        rm /var/lib/vpn-manager/main.json
        mkdir -p /run/desktop-fixture/applications
        launchers=/run/desktop-fixture/applications
        printf "\"%s\"" "$launchers" | SUDO_UID=1000 /usr/local/libexec/vpn-manager-admin \
            exclude add app viewer.desktop > "$2/desktop-rule.json"
        cp /run/systemctl.log "$2/before-desktop-uninstall"
        rc=0
        SUDO_UID=1000 /bin/bash "$1/scripts/uninstall.sh" > "$2/uninstall-refusal" 2>&1 || rc=$?
        test "$rc" -eq 1
        grep -q "vpn exclude disable ID" "$2/uninstall-refusal"
        cmp "$2/before-desktop-uninstall" /run/systemctl.log
        sha256sum --check --status /var/lib/vpn-manager/installed.sha256
        SUDO_UID=1000 /usr/local/libexec/vpn-manager-admin exclude disable 1 > "$2/desktop-rule.json"

        printf "%s\n" "# VPN Manager Exclude App fixture" > "$launchers/viewer.desktop"
        printf "%s\n" "[Desktop Entry]" "Exec=/usr/bin/true" > "$launchers/personal.desktop"
        cp "$launchers/viewer.desktop" "$2/managed-launcher"
        cp "$launchers/personal.desktop" "$2/personal-launcher"
        rc=0
        SUDO_UID=1000 /bin/bash "$1/scripts/uninstall.sh" > "$2/uninstall-refusal" 2>&1 || rc=$?
        test "$rc" -eq 1
        grep -q "Desktop launcher remains: viewer.desktop" "$2/uninstall-refusal"
        cmp "$2/before-desktop-uninstall" /run/systemctl.log
        cmp "$2/managed-launcher" "$launchers/viewer.desktop"
        sha256sum --check --status /var/lib/vpn-manager/installed.sha256
        rm "$launchers/viewer.desktop"
        legacy_launchers=/run/legacy-xdg/applications
        mkdir -p "$legacy_launchers"
        printf "%s\n" "Exec=/usr/local/bin/vpn exclude open legacy.desktop -- /usr/bin/true" \
            > "$legacy_launchers/legacy.desktop"
        rc=0
        SUDO_UID=1000 /bin/bash "$1/scripts/uninstall.sh" --desktop-data-home /run/legacy-xdg \
            > "$2/uninstall-refusal" 2>&1 || rc=$?
        test "$rc" -eq 1
        grep -q "Desktop launcher remains: legacy.desktop" "$2/uninstall-refusal"
        cmp "$2/before-desktop-uninstall" /run/systemctl.log
        rm "$legacy_launchers/legacy.desktop"
        touch /etc/systemd/system/foreign.service
        rc=0
        VPN_TEST_GUARD_DEPENDENTS=systemd-networkd.service SUDO_UID=1000 \
            /bin/bash "$1/scripts/uninstall.sh" > "$2/uninstall-refusal" 2>&1 || rc=$?
        test "$rc" -eq 1
        grep -q "still depends" "$2/uninstall-refusal"
        ! grep -qx "stop $guard" /run/systemctl.log
        SUDO_UID=1000 /bin/bash "$app/uninstall.sh"
        test ! -e "$app/install.sh"
        test ! -e "$app/uninstall.sh"
        test ! -e /usr/local/bin/vpn
        cmp "$2/personal-launcher" "$launchers/personal.desktop"
        test ! -e /etc/sudoers.d/vpn-manager
        test -e /etc/systemd/system/foreign.service
        test ! -e /etc/systemd/system/vpn-manager-auto@.timer
        cmp "$2/settings" /etc/vpn-manager/settings.json
        grep -qx fixture /etc/vpn-manager/profiles/preserved
        snapshot > "$2/after-uninstall"
        diff -u "$2/before" "$2/after-uninstall"
        SUDO_UID=1000 /bin/bash "$1/scripts/uninstall.sh"
        echo "Lulus: instalasi, upgrade, uninstall, izin, unit dan snapshot jaringan."
    ' vpn-manager-test "$repo" "$scratch"
