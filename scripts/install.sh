#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin

script="$(realpath -- "${BASH_SOURCE[0]}")"
source_dir="$(dirname -- "$(dirname -- "$script")")"
if (( EUID != 0 )); then
    exec sudo -- /bin/bash "$script" "$@"
fi

owner_uid="${SUDO_UID:-}"
if [[ $# != 0 || ! "$owner_uid" =~ ^[1-9][0-9]*$ ]]; then
    echo "Jalankan bash scripts/install.sh dari akun pemilik dengan akses sudo." >&2
    exit 2
fi

umask 022
app_dir=/usr/local/lib/vpn-manager
install -d -m 0755 "$app_dir/vpn_manager" /usr/local/bin /usr/local/libexec
install -d -m 0700 /etc/vpn-manager /etc/vpn-manager/profiles /run/vpn-manager /var/lib/vpn-manager
for package in vpn_manager vpn_manager/linux vpn_manager/services; do
    install -d -m 0755 "$app_dir/$package"
    install -m 0644 "$source_dir/src/$package/"*.py "$app_dir/$package/"
done

if [[ ! -e /etc/vpn-manager/settings.json ]]; then
    settings="$(mktemp /etc/vpn-manager/.settings.XXXXXX)"
    printf '{"owner_uid": %s}\n' "$owner_uid" > "$settings"
    mv -T -- "$settings" /etc/vpn-manager/settings.json
fi

install -m 0755 "$source_dir/scripts/vpn" /usr/local/bin/vpn
echo "VPN Manager terpasang. Jalankan vpn doctor untuk memeriksa dependensi."
