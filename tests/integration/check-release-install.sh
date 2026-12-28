#!/bin/bash
# Run only on a disposable GitHub-hosted Ubuntu runner inside unshare --net --mount.
set -Eeuo pipefail
trap 'printf "Release check failed at line %s.\n" "$LINENO" >&2' ERR
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted && $EUID == 0 ]]
[[ $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]]
[[ $(readlink /proc/self/ns/mnt) != "$(readlink /proc/1/ns/mnt)" ]]
[[ ! -e /etc/vpn-manager && ! -e /usr/local/bin/vpn ]]
scenario=$1
previous=${5:-v1.3.0}
owner=$2
candidate=${4:-v1.1.1}
tests_dir=$(realpath "$(dirname "$0")/../unit")
private_gum=/usr/local/lib/vpn-manager/gum
if command -v gum; then
    echo "The installer test requires a runner without Gum." >&2
    exit 1
fi
test ! -e "$private_gum"
cd "$3"

# Embed the fixture location because the installer crosses sudo's environment boundary.
printf '#!/bin/bash\nfixture_dir=%q\ncandidate=%q\n' "$PWD" "$candidate" > fixture-curl
cat >> fixture-curl <<'CURL'
case "${!#}" in
    https://milyarderpro.github.io/vpnku/install.sh) cat "$fixture_dir/install.sh" ;;
    https://api.github.com/repos/milyarderpro/vpnku/releases/latest) cat "$fixture_dir/release.json" ;;
    https://github.com/milyarderpro/vpnku/releases/download/v1.1.0/vpn-manager.zip) cat "$fixture_dir/legacy.zip" ;;
    "https://github.com/milyarderpro/vpnku/releases/download/$candidate/vpn-manager.zip") cat "$fixture_dir/vpn-manager.zip" ;;
    https://github.com/milyarderpro/vpnku/releases/download/v1.3.[01]/vpn-manager.zip) cat "$fixture_dir/legacy.zip" ;;
    https://github.com/charmbracelet/gum/releases/download/v0.17.0/gum_0.17.0_Linux_x86_64.tar.gz)
        [[ "${@: -3:1}" == --output ]] || exit 2
        cat "$fixture_dir/$(cat "$fixture_dir/gum-asset")" > "${@: -2:1}" ;;
    *) exit 1 ;;
esac
CURL
chmod 0755 fixture-curl
mount --bind "$PWD/fixture-curl" /usr/bin/curl

as_owner() { runuser -u "$owner" -- "$@"; }
vpn() { as_owner /usr/local/bin/vpn "$@"; }
printf 'gum.tar.gz\n' > gum-asset
release() {
    local tag=$1 digest
    digest=$(sha256sum "$2" | cut -d' ' -f1)
    printf '{"tag_name":"%s","draft":false,"prerelease":false,"assets":[{"name":"vpn-manager.zip","digest":"sha256:%s"}]}\n' \
        "$tag" "$digest" > release.json
}
network_snapshot() {
    ip -j -4 rule show
    ip -j -6 rule show
    ip -j -4 route show table all
    ip -j -6 route show table all
    cat /etc/resolv.conf
    nft -s list ruleset
}
unit_snapshot() {
    find /etc/systemd/system /run/systemd/system -type l -name 'vpn-manager*' -printf '%p -> %l\n' | sort
    systemctl list-units --state=active,activating --no-legend --no-pager |
        awk '$1 ~ /^vpn-manager/'
}
install_stable() { as_owner bash -o pipefail -c 'curl -q -fsSL --proto =https https://milyarderpro.github.io/vpnku/install.sh | bash'; }
profile_fixture() {
    local private peer
    private=$(wg genkey)
    peer=$(wg genkey | wg pubkey)
    printf '[Interface]\nPrivateKey = %s\nAddress = 10.8.0.2/32\nDNS = 10.8.0.1\n\n[Peer]\nPublicKey = %s\nAllowedIPs = 0.0.0.0/0\nEndpoint = 198.51.100.1:51820\n' \
        "$private" "$peer" > "$1"
    chown "$owner" "$1"
}
assert_gum_status() {
    vpn doctor --json | python3 -c '
import json, sys
r = json.load(sys.stdin)
assert r["schema_version"] == 1 and r["missing_packages"] == [], r
assert (r["gum"]["status"], r["gum"]["version"]) == (sys.argv[1], sys.argv[2] or None), r
' "$1" "$2"
}
check_menu() {
    as_owner env "PYTHONPATH=$tests_dir" EXPECT_MENU="$1" EXPECT_VERSION="${2:-}" /usr/bin/python3 -B - <<'PY'
import os
from test_menu_pty import GumSession

expect_menu = os.environ["EXPECT_MENU"] == "ready"
with GumSession("""
import os
import subprocess

assert os.geteuid()
result = subprocess.run(["/usr/local/bin/vpn", "menu", "--no-color"])
print(f"MENU_EXIT_{result.returncode}")
""") as session:
    if expect_menu:
        if version := os.environ["EXPECT_VERSION"]:
            session.expect(f"VPN MANAGER {version}".encode())
        session.expect(b"Private keys")
        session.send(b"\x1b")
        session.expect(b"MENU_EXIT_0")
    else:
        session.expect(b"Gum is required")
        session.expect(b"MENU_EXIT_2")
PY
}
assert_schedule_off() {
    vpn schedule "$1" status --json | python3 -c '
import json, sys
r = json.load(sys.stdin)
assert r["schema_version"] == 1, r
assert r["scheduled_reconnect"] == {
    "interval_seconds": 0, "status": "off", "next_at": None,
    "before_ip": None, "after_ip": None,
}, r
'
}
assert_auto_resolve() {
    vpn auto-resolve-duplicate-ip "$1" status --json | jq -e --argjson enabled "$2" '
        .schema_version == 1 and
        (.auto_resolve_duplicate_ip |
            .enabled == $enabled and .pending == false and .attempts == 0 and
            .status == (if $enabled then "offline" else "off" end) and
            has("max_attempts") and .max_attempts == null and .duplicates == [] and
            .reason == null and .next_retry == null)
    ' >/dev/null
}
autostart_settings() {
    vpn autostart "$@" --json | jq -S '{schema_version, profile, autostart, autostart_armed}'
}
assert_managed_gum() {
    assert_gum_status ready 0.17.0
    [[ "$(stat -c '%u:%g:%a' "$private_gum")" == 0:0:755 ]]
    grep -Fq "  $private_gum" /var/lib/vpn-manager/installed.sha256
    sha256sum --check --status /var/lib/vpn-manager/installed.sha256
}
uninstall() {
    as_owner /bin/bash /usr/local/lib/vpn-manager/uninstall.sh
    test ! -e "$private_gum"
    test ! -e /usr/local/bin/vpn
    test ! -e /var/lib/vpn-manager/installed.sha256
}

ip link set lo up
ip link add uplink type veth peer name gateway
ip link set uplink up
ip link set gateway up
ip -4 addr add 10.0.2.15/24 dev uplink
ip -4 route add default via 10.0.2.2 dev uplink
timeout 10s bash -c 'while ip -6 addr show tentative | grep -q tentative; do sleep 0.1; done'
network_snapshot > network-before

case "$scenario" in
    gum-fresh|gum-upgrade)
        unit_snapshot > units-before
        if [[ $scenario == gum-fresh ]]; then
            release "$candidate" vpn-manager.zip
            install_stable
            assert_managed_gum
            check_menu ready
            test -z "$(find /etc/vpn-manager/profiles -mindepth 1 -print -quit)"
        else
            unzip -p legacy.zip docs/install.sh > install.sh
            release v1.1.0 legacy.zip
            install_stable
            cmp install.sh /usr/local/lib/vpn-manager/install.sh
            vpn --version | grep -Fx 'VPN Manager v1.1.0'
            vpn doctor --json | python3 -c 'import json, sys; assert "gum" not in json.load(sys.stdin)'
            check_menu missing
            echo "PASS published v1.1.0 reproduces the missing Gum regression."
            umask 077
            profile_fixture legacy.conf
            vpn import "$PWD/legacy.conf" legacy --label 'Saved SOCKS5' --port 1081 --json
            vpn autostart legacy on --json
            unit_snapshot > units-before
            config_files=(/etc/vpn-manager/settings.json /etc/vpn-manager/profiles/legacy.json
                          /etc/vpn-manager/profiles/keys/*.key /var/lib/vpn-manager/vpm-legacy.autostart)
            sha256sum "${config_files[@]}" > preserved.sha256
            sha256sum /var/lib/vpn-manager/installed.sha256 > installed-before.sha256
            umask 022

            release "$candidate" vpn-manager.zip
            printf 'bad Gum archive\n' > corrupt.tar.gz
            for fault in unavailable corrupt.tar.gz; do
                printf '%s\n' "$fault" > gum-asset
                if vpn update > update-error 2>&1; then
                    echo "Update unexpectedly succeeded for $fault." >&2
                    exit 1
                fi
                if [[ $fault == unavailable ]]; then
                    grep -F 'Gum download failed' update-error
                else
                    grep -F 'Gum SHA-256 did not match' update-error
                fi
                sha256sum --check --status preserved.sha256 installed-before.sha256
                sha256sum --check --status /var/lib/vpn-manager/installed.sha256
                vpn --version | grep -Fx 'VPN Manager v1.1.0'
                test ! -e "$private_gum"
                unit_snapshot | cmp units-before
                network_snapshot | cmp network-before
            done
            echo "PASS failed download and corrupt Gum leave v1.1.0 intact."

            printf 'gum.tar.gz\n' > gum-asset
            vpn update
            assert_managed_gum
            check_menu ready
            sha256sum --check --status preserved.sha256
            echo "PASS vpn update from the published v1.1.0 without Gum."

            # An old external binary must remain intact while the menu uses its fallback.
            install -m 0755 gum-old /usr/local/bin/gum
            sha256sum /usr/local/bin/gum > external.sha256
        fi
        printf 'unavailable\n' > gum-asset
        sha256sum "$private_gum" > managed.sha256
        vpn update
        sha256sum --check --status managed.sha256
        assert_managed_gum
        check_menu ready
        ;;
    fresh)
        unit_snapshot > units-before
        release "$candidate" vpn-manager.zip
        install_stable
        assert_managed_gum
        vpn public-access show --json | python3 -c 'import json, sys; assert json.load(sys.stdin)["public_access"] == "automatic"'
        test ! -e /var/lib/vpn-manager/main.json
        test -z "$(find /etc/vpn-manager/profiles -mindepth 1 -print -quit)"
        umask 077
        profile_fixture fresh.conf
        vpn import "$PWD/fresh.conf" fresh --label 'Fresh SOCKS5' --port 1081 --json
        assert_schedule_off fresh
        assert_auto_resolve fresh true
        umask 022
        ;;
    upgrade)
        unzip -p legacy.zip docs/install.sh > install.sh
        release "$previous" legacy.zip
        install_stable
        grep -Fqx "$previous" /usr/local/lib/vpn-manager/RELEASE
        vpn --version | grep -Fx "VPN Manager $previous"
        assert_managed_gum
        umask 077
        profile_fixture legacy.conf
        profile_fixture primary.conf
        profile_fixture opted.conf
        profile_fixture unset.conf
        vpn import "$PWD/legacy.conf" legacy --label 'Saved SOCKS5' --port 1081 --json
        vpn import "$PWD/primary.conf" primary --label 'Saved main VPN' --json
        vpn import "$PWD/opted.conf" opted --label 'Explicit On' --port 1082 --json
        vpn import "$PWD/unset.conf" unset --label 'No preference' --json
        vpn auto-resolve-duplicate-ip opted on --apply --json | jq -e '.auto_resolve_duplicate_ip.enabled'
        vpn auto-resolve-duplicate-ip legacy on --apply --json >/dev/null
        vpn auto-resolve-duplicate-ip legacy off --json | jq -e '.auto_resolve_duplicate_ip.enabled == false'
        if [[ $previous == v1.3.0 ]]; then
            test ! -e /var/lib/vpn-manager/vpm-legacy.duplicate-ip.json
        else
            assert_auto_resolve legacy false
        fi
        test ! -e /var/lib/vpn-manager/vpm-unset.duplicate-ip.json
        vpn exclude add ip 192.0.2.20 --json
        vpn exclude add subnet 192.0.2.64/26 --json
        vpn exclude add app chrome --json
        vpn exclude disable 2 --json
        vpn exclude list --json > exclude-before
        # Seed a disconnected main profile, then save its setting through the released CLI.
        /usr/bin/python3 -B - <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, "/usr/local/lib/vpn-manager")
from vpn_manager import config

config.write_json(Path("/var/lib/vpn-manager/main.json"), {
    "profile": "primary", "token": "a" * 32, "endpoint": "198.51.100.1",
    "desired_up": False,
    "guard": {"uplinks": ["uplink"], "local": [["uplink", "10.0.2.0/24"]],
              "tailscale": False, "ipv6": False, "public_access_mode": "restricted",
              "track_public_admin": True, "passthrough": True,
              "public_admin": [{"service": "ssh", "uplink": "uplink", "address": "10.0.2.15",
                                "port": 22, "sources": ["8.8.8.8/32"]}]},
})
PY
        vpn kill-switch primary off --allow-direct --json | jq -e '.main_vpn.kill_switch == "off"'
        autostart_settings legacy on > legacy-autostart
        autostart_settings primary on > primary-autostart
        systemctl is-enabled --quiet vpn-manager-auto@legacy.timer
        systemctl is-enabled --quiet vpn-manager-auto@primary.timer
        vpn schedule legacy 3h --json
        unit_snapshot > units-before
        vpn public-admin list --json | jq -Se '.public_admin | select(length == 1)' > grants-before
        config_files=(/var/lib/vpn-manager/profile-confirmation.key
                      /var/lib/vpn-manager/vpm-legacy.schedule.json
                      /var/lib/vpn-manager/vpm-opted.duplicate-ip.json
                      /etc/vpn-manager/settings.json /var/lib/vpn-manager/{main,exclusions}.json
                      /etc/vpn-manager/profiles/{legacy,primary,opted,unset}.json /etc/vpn-manager/profiles/keys/*.key
                      /var/lib/vpn-manager/vpm-{legacy,primary}.autostart)
        sha256sum "${config_files[@]}" > preserved.sha256
        vpn public-access show --json | python3 -c 'import json, sys; assert json.load(sys.stdin)["public_access"] == "restricted"'
        umask 022

        unzip -p vpn-manager.zip docs/install.sh > install.sh
        release "$candidate" vpn-manager.zip
        vpn update | tee upgrade.log
        if [[ $previous == v1.3.0 ]]; then
            grep -Fq 'v1.3.0 tidak bisa membedakan Off dari belum diatur' upgrade.log
        fi
        assert_managed_gum
        sha256sum --check --status preserved.sha256
        /usr/bin/python3 -B - <<'PY'
import json
import stat
import sys
from pathlib import Path

sys.path.insert(0, "/usr/local/lib/vpn-manager")
from vpn_manager.services.main_vpn import require
from vpn_manager.services.profiles import ProfileStore
from vpn_manager.wg_config import parse_wireguard

store = ProfileStore()
profiles = store.list()
assert [(profile.name, profile.label, profile.port) for profile in profiles] == [
    ("legacy", "Saved SOCKS5", 1081), ("opted", "Explicit On", 1082),
    ("primary", "Saved main VPN", None), ("unset", "No preference", None),
]
keys = {key.public_key: key for key in store.keys.list()}
assert len(keys) == len(profiles) == len({profile.key_id for profile in profiles})
for profile in profiles:
    expected = parse_wireguard(Path(f"{profile.name}.conf").read_bytes())
    assert keys[profile.key_id].value == expected.private_key, "Saved key changed"
    assert profile.wireguard.private_key == expected.private_key, "Profile key changed"
    assert profile.wireguard.endpoint_host == expected.endpoint_host
    path = store.directory / (profile.name + ".json")
    assert "PrivateKey" not in json.loads(path.read_text())["wireguard"]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
main = require()
assert main.profile == "primary" and not main.kill_switch and not main.desired_up
PY
        autostart_settings legacy status | cmp legacy-autostart
        autostart_settings primary status | cmp primary-autostart
        vpn exclude list --json | python3 -c '
import json, sys
with open("exclude-before") as original:
    assert json.load(sys.stdin)["exclusions"] == json.load(original)["exclusions"]'
        vpn public-access show --json | python3 -c 'import json, sys; assert json.load(sys.stdin)["public_access"] == "restricted"'
        vpn public-admin list --json | jq -S '.public_admin' | cmp grants-before
        vpn schedule legacy status --json | jq -e '
            .scheduled_reconnect |
            .interval_seconds == 10800 and .status == "paused" and .next_at == null
        ' >/dev/null
        assert_schedule_off primary
        assert_auto_resolve opted true
        assert_auto_resolve unset true
        if [[ $previous == v1.3.0 ]]; then
            assert_auto_resolve legacy true
            echo 'PASS v1.3.0 Off, unset and On all migrate to On.'
        else
            assert_auto_resolve legacy false
            echo 'PASS explicit Off survives upgrade from v1.3.1.'
        fi
        network_snapshot | cmp network-before
        unit_snapshot | cmp units-before
        vpn auto-resolve-duplicate-ip legacy off --json >/dev/null
        assert_auto_resolve legacy false
        sha256sum /var/lib/vpn-manager/vpm-legacy.duplicate-ip.json >> preserved.sha256
        vpn update
        sha256sum --check --status preserved.sha256
        assert_auto_resolve legacy false
        assert_auto_resolve opted true
        assert_auto_resolve unset true
        echo 'PASS explicit Off survives another update with the same candidate.'
        ;;
    *) exit 2 ;;
esac

grep -qx "$candidate" /usr/local/lib/vpn-manager/RELEASE
vpn --version | grep -Fx "VPN Manager $candidate"
vpn --json --version | python3 -c 'import json, sys; assert json.load(sys.stdin) == {"schema_version": 1, "version": sys.argv[1]}' "${candidate#v}"
sha256sum --check --status /var/lib/vpn-manager/installed.sha256
systemd-analyze verify --man=no --generators=no /etc/systemd/system/vpn-manager*.{service,timer}
unit_snapshot | cmp units-before
network_snapshot | cmp network-before
echo "PASS $scenario $candidate: verified release, installed files, systemd units and unchanged network."
if [[ $scenario == upgrade ]]; then
    echo "PASS upgrade from $previous retained profiles, keys, SOCKS5 port, main VPN settings, schedule, autostart, Exclude and Restricted Public Access."
fi
if [[ $scenario == fresh || $scenario == upgrade ]]; then
    check_menu ready "$candidate"
    if [[ $scenario == fresh ]]; then
        test -z "$(find /var/lib/vpn-manager -maxdepth 1 -name '*.schedule.json' -print -quit)"
    fi
    echo 'PASS Scheduled Reconnect, Auto Resolve Duplicate IP default On and installed Gum menu version.'
fi
if [[ $scenario == gum-fresh ]]; then
    uninstall
    install -m 0755 gum-current /usr/local/bin/gum
    sha256sum /usr/local/bin/gum > external.sha256
    # A compatible external Gum is reused even though its download URL is unavailable.
    install_stable
    test ! -e "$private_gum"
    assert_gum_status ready 0.17.0
    check_menu ready
    uninstall
    sha256sum --check --status external.sha256
    echo "PASS reinstallation and uninstall, with both private and compatible external Gum."
elif [[ $scenario == gum-upgrade ]]; then
    sha256sum --check --status preserved.sha256 external.sha256
    # Inspect the old version with the same detector used by doctor and menu.
    as_owner /usr/bin/python3 -I -B -c '
import sys
sys.path.insert(0, "/usr/local/lib/vpn-manager")
from vpn_manager.linux.gum import check_gum
assert check_gum("/usr/local/bin/gum").status == "outdated"
'
    uninstall
    sha256sum --check --status preserved.sha256 external.sha256
    echo "PASS repeat upgrade and uninstall preserve profiles, key, port, autostart setting and external Gum."
fi
