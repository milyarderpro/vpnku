#!/bin/bash
# Disposable Ubuntu guest only. Simulate GitHub, leave sudo and installer real.
set -euo pipefail
test "$(cat /var/lib/cloud/data/instance-id)" = vpn-lab
cd /opt/vpn-lab
tag=v1.0.0
if [[ ${1:-install} == upgrade ]]; then
    tag=v1.0.1
    cp candidate.zip vpn-manager.zip
fi
digest=$(sha256sum vpn-manager.zip | cut -d' ' -f1)
printf '{"tag_name":"%s","draft":false,"prerelease":false,"assets":[{"name":"vpn-manager.zip","digest":"sha256:%s"}]}' "$tag" "$digest" > release.json
cat > fixture-curl <<'CURL'
#!/bin/bash
case "${!#}" in
    https://api.github.com/repos/milyarderpro/vpnku/releases/latest) cat /opt/vpn-lab/release.json ;;
    https://github.com/milyarderpro/vpnku/releases/download/v1.0.[01]/vpn-manager.zip) cat /opt/vpn-lab/vpn-manager.zip ;;
    *) exit 1 ;;
esac
CURL
chmod 755 fixture-curl
chmod 644 release.json vpn-manager.zip
mount --bind "$PWD/fixture-curl" /usr/bin/curl
if [[ ${1:-install} == upgrade ]]; then
    runuser -u ubuntu -- /usr/local/bin/vpn update
    grep -qx "$tag" /usr/local/lib/vpn-manager/RELEASE
    sha256sum --check --status /var/lib/vpn-manager/installed.sha256
    exit
fi
# A fresh host lacks the SOCKS5 package. Supply a real terminal for APT.
test ! -x /usr/bin/microsocks
printf 'Y\n' | runuser -u ubuntu -- script -qec 'bash < docs/install.sh' /dev/null
test -x /usr/bin/microsocks
grep -qx v1.0.0 /usr/local/lib/vpn-manager/RELEASE
cp /etc/vpn-manager/settings.json owner-before
runuser -u ubuntu -- /usr/local/bin/vpn update
cmp owner-before /etc/vpn-manager/settings.json
sha256sum --check --status /var/lib/vpn-manager/installed.sha256
test ! -e /var/lib/vpn-manager/main.json
