#!/bin/bash
# Run only on a disposable GitHub-hosted Ubuntu runner inside unshare --net --mount.
set -Eeuo pipefail
trap 'printf "Release check failed at line %s.\n" "$LINENO" >&2' ERR
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted && $EUID == 0 ]]
[[ $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]]
[[ $(readlink /proc/self/ns/mnt) != "$(readlink /proc/1/ns/mnt)" ]]
[[ ! -e /etc/vpn-manager && ! -e /usr/local/bin/vpn ]]
scenario=$1
owner=$2
export VPN_RELEASE_FIXTURE=$3
cd "$VPN_RELEASE_FIXTURE"

cat > fixture-curl <<'CURL'
#!/bin/bash
case "${!#}" in
    https://milyarderpro.github.io/vpnku/install.sh) cat "$VPN_RELEASE_FIXTURE/install.sh" ;;
    https://api.github.com/repos/milyarderpro/vpnku/releases/latest) cat "$VPN_RELEASE_FIXTURE/release.json" ;;
    https://github.com/milyarderpro/vpnku/releases/download/v1.0.0/vpn-manager.zip) cat "$VPN_RELEASE_FIXTURE/legacy.zip" ;;
    https://github.com/milyarderpro/vpnku/releases/download/v1.1.0/vpn-manager.zip) cat "$VPN_RELEASE_FIXTURE/vpn-manager.zip" ;;
    *) exit 1 ;;
esac
CURL
chmod 0755 fixture-curl
mount --bind "$PWD/fixture-curl" /usr/bin/curl

as_owner() { runuser -u "$owner" -- "$@"; }
vpn() { as_owner /usr/local/bin/vpn "$@"; }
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
    systemctl list-unit-files --no-legend --no-pager |
        awk '$1 ~ /^vpn-manager/ && ($2 == "enabled" || $2 == "enabled-runtime") {print $1}'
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

ip link set lo up
ip link add uplink type veth peer name gateway
ip link set uplink up
ip link set gateway up
ip -4 addr add 10.0.2.15/24 dev uplink
ip -4 route add default via 10.0.2.2 dev uplink
timeout 10s bash -c 'while ip -6 addr show tentative | grep -q tentative; do sleep 0.1; done'
network_snapshot > network-before

case "$scenario" in
    fresh)
        unit_snapshot > units-before
        release v1.1.0 vpn-manager.zip
        install_stable
        vpn public-access show --json | python3 -c 'import json, sys; assert json.load(sys.stdin)["public_access"] == "automatic"'
        test ! -e /var/lib/vpn-manager/main.json
        test -z "$(find /etc/vpn-manager/profiles -mindepth 1 -print -quit)"
        ;;
    upgrade)
        release v1.0.0 legacy.zip
        install_stable
        grep -qx v1.0.0 /usr/local/lib/vpn-manager/RELEASE
        umask 077
        profile_fixture legacy.conf
        profile_fixture primary.conf
        vpn import "$PWD/legacy.conf" legacy --label 'Saved SOCKS5' --port 1081 --json
        vpn import "$PWD/primary.conf" primary --label 'Saved main VPN' --json
        vpn exclude add ip 192.0.2.20 --json
        vpn exclude add subnet 192.0.2.64/26 --json
        vpn exclude add app chrome --json
        vpn exclude disable 2 --json
        vpn exclude list --json > exclude-before
        # Use the old persisted main state format without activating a tunnel or starting a timer.
        /usr/bin/python3 -B - <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, "/usr/local/lib/vpn-manager")
from vpn_manager import config

config.write_json(Path("/var/lib/vpn-manager/main.json"), {
    "profile": "primary", "token": "a" * 32, "endpoint": "198.51.100.1",
    "guard": {"uplinks": ["uplink"], "local": [["uplink", "10.0.2.0/24"]],
              "tailscale": False, "ipv6": False},
})
PY
        vpn autostart legacy on --json > legacy-autostart
        vpn autostart primary on --json > primary-autostart
        unit_snapshot > units-before
        grep -qx vpn-manager-auto@legacy.timer units-before
        grep -qx vpn-manager-auto@primary.timer units-before
        config_files=(/etc/vpn-manager/settings.json /var/lib/vpn-manager/{main,exclusions}.json
                      /var/lib/vpn-manager/vpm-{legacy,primary}.autostart)
        sha256sum "${config_files[@]}" > preserved.sha256
        umask 022

        release v1.1.0 vpn-manager.zip
        vpn update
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
    ("legacy", "Saved SOCKS5", 1081), ("primary", "Saved main VPN", None),
]
keys = {key.public_key: key for key in store.keys.list()}
assert len(keys) == len(profiles) == len({profile.key_id for profile in profiles})
for profile in profiles:
    expected = parse_wireguard(Path(f"{profile.name}.conf").read_bytes())
    assert keys[profile.key_id].value == expected.private_key, "Migrated key changed"
    assert profile.wireguard.private_key == expected.private_key, "Profile key changed"
    assert profile.wireguard.endpoint_host == expected.endpoint_host
    path = store.directory / (profile.name + ".json")
    assert "PrivateKey" not in json.loads(path.read_text())["wireguard"]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
assert require().profile == "primary"
PY
        vpn autostart legacy status --json | cmp legacy-autostart
        vpn autostart primary status --json | cmp primary-autostart
        vpn exclude list --json | python3 -c '
import json, sys
with open("exclude-before") as original:
    assert json.load(sys.stdin)["exclusions"] == json.load(original)["exclusions"]'
        vpn public-access show --json | python3 -c 'import json, sys; assert json.load(sys.stdin)["public_access"] == "disabled"'
        vpn public-admin list --json | python3 -c 'import json, sys; assert json.load(sys.stdin)["public_admin"] == []'
        sha256sum /etc/vpn-manager/profiles/{legacy,primary}.json /etc/vpn-manager/profiles/keys/*.key > migrated.sha256
        vpn update
        sha256sum --check --status preserved.sha256 migrated.sha256
        ;;
    *) exit 2 ;;
esac

grep -qx v1.1.0 /usr/local/lib/vpn-manager/RELEASE
vpn --version | grep -Fx 'VPN Manager v1.1.0'
vpn --json --version | python3 -c 'import json, sys; assert json.load(sys.stdin) == {"schema_version": 1, "version": "1.1.0"}'
sha256sum --check --status /var/lib/vpn-manager/installed.sha256
systemd-analyze verify --man=no --generators=no /etc/systemd/system/vpn-manager*.{service,timer}
unit_snapshot | cmp units-before
network_snapshot | cmp network-before
echo "PASS $scenario v1.1.0: verified release, installed files, systemd units and unchanged network."
if [[ $scenario == upgrade ]]; then
    echo 'PASS preserved profiles, private key, SOCKS5 port, main VPN, autostart, Exclude and default-off Public Access after repeat upgrade.'
fi
