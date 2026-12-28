#!/bin/bash
set -euo pipefail
owner_path="$PATH"
export PATH=/usr/sbin:/usr/bin:/sbin:/bin

script="$(realpath -- "${BASH_SOURCE[0]}")"
source_dir="$(dirname -- "$(dirname -- "$script")")"
if (( EUID != 0 && $# == 0 )); then
    exec sudo -- /bin/bash "$script" --owner-path "$owner_path"
fi

owner_uid="${SUDO_UID:-}"
owner_path="/usr/local/bin:$PATH"
if (( EUID == 0 && $# == 2 )) && [[ $1 == --owner-path ]]; then
    owner_path="$2"
    shift 2
fi
if (( EUID != 0 || $# != 0 )) || [[ ! "$owner_uid" =~ ^[1-9][0-9]*$ ]]; then
    echo "Jalankan bash scripts/install.sh dari akun pemilik dengan akses sudo." >&2
    exit 2
fi
owner_name="$(getent passwd "$owner_uid" | cut -d: -f1)"
if [[ ! "$owner_name" =~ ^[a-zA-Z_][a-zA-Z0-9_-]*$ ]]; then
    echo "Nama akun pemilik tidak bisa dipakai untuk konfigurasi sudo VPN Manager." >&2
    exit 2
fi

if ! /usr/bin/python3 -I -c 'import rich' 2>/dev/null; then
    echo "Missing Rich. Run sudo apt install python3-rich" >&2
    exit 1
fi

release=source
if [[ -f "$source_dir/RELEASE" ]]; then
    release=$(cat "$source_dir/RELEASE")
    [[ $release =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || exit 2
fi
test -s "$source_dir/docs/install.sh"
test -s "$source_dir/scripts/uninstall.sh"
umask 022
app_dir=/usr/local/lib/vpn-manager
settings_file=/etc/vpn-manager/settings.json
mkdir -p -m 0700 /run/vpn-manager
exec 9>>/run/vpn-manager/changes.lock
if ! flock -n 9; then
    echo "VPN busy. Waiting up to 30 seconds..." >&2
    if ! flock -w 30 9; then
        echo "VPN still busy. Try again later." >&2
        exit 4
    fi
fi
mkdir -p -m 0700 /var/lib/vpn-manager
exec 8>>/var/lib/vpn-manager/recovery.lock
if ! flock -n 8 || [[ -e /var/lib/vpn-manager/recovery.json ]]; then
    echo "VPN recovery pending or busy. Resolve it before installing." >&2
    exit 4
fi
mkdir -p -m 0700 /etc/vpn-manager /etc/vpn-manager/profiles
if [[ -e "$settings_file" ]]; then
    installed_uid="$(/usr/bin/python3 -I -c '
import json
import sys

with open(sys.argv[1], encoding="utf-8") as settings:
    print(json.load(settings)["owner_uid"])
' "$settings_file")"
    if [[ "$installed_uid" != "$owner_uid" ]]; then
        echo "Jalankan installer dari akun pemilik VPN Manager yang terdaftar." >&2
        exit 3
    fi
fi

if [[ -e /var/lib/vpn-manager/main.json || -L /var/lib/vpn-manager/main.json ]]; then
    if ! /usr/bin/python3 -I -B -c '
import sys

sys.path.insert(0, sys.argv[1])
from vpn_manager.errors import VpnError
from vpn_manager.linux.main_network import nftables_service_state, upgrade_gateways_supported
from vpn_manager.services.main_vpn import require

if nftables_service_state() != "compatible":
    raise SystemExit("Upgrade blocked. Configured main VPN requires nftables.service to be absent or permanently masked and inactive.")
try:
    guard = require().guard
except (VpnError, OSError):
    raise SystemExit("Upgrade blocked. Configured main VPN state could not be verified.") from None
if not upgrade_gateways_supported(guard.uplinks, guard.local):
    raise SystemExit("Upgrade blocked. The default gateway must use a saved connected private LAN on its uplink.")
' "$source_dir/src"; then
        echo "Existing installation retained." >&2
        exit 1
    fi
fi

owned_file() {
    local installed_manifest=/var/lib/vpn-manager/installed.sha256
    local checksum file
    [[ -f "$installed_manifest" ]] || return 1
    while read -r checksum file; do
        if [[ "$file" == "$1" ]]; then
            printf '%s  %s\n' "$checksum" "$file" | sha256sum --check --status
            return
        fi
    done < "$installed_manifest"
    return 1
}

owned_cli() {
    if [[ ! -f /var/lib/vpn-manager/installed.sha256 ]]; then
        cmp -s "$source_dir/scripts/vpn" /usr/local/bin/vpn
    else
        owned_file /usr/local/bin/vpn
    fi
}

# The public CLI name can belong to another application.
if [[ -L /usr/local/bin/vpn ]] || { [[ -e /usr/local/bin/vpn ]] && ! owned_cli; }; then
    echo "Install blocked. /usr/local/bin/vpn is already in use." >&2
    exit 3
fi

gum_stage=
sudoers=
manifest=
cleanup() {
    [[ -z "$sudoers" ]] || rm -f -- "$sudoers"
    [[ -z "$manifest" ]] || rm -f -- "$manifest"
    [[ -z "$gum_stage" ]] || rm -rf -- "$gum_stage"
}
trap cleanup EXIT

gum="$app_dir/gum"
keep_gum=false
if [[ -e "$gum" || -L "$gum" ]]; then
    if [[ ! -f "$gum" || -L "$gum" ]] || ! owned_file "$gum"; then
        echo "Install blocked. Review the unmanaged or modified file $gum." >&2
        exit 3
    fi
    keep_gum=true
fi

gum_ready() {
    # The owner's PATH is used only after dropping privileges.
    runuser -u "$owner_name" -- /usr/bin/env "PATH=$owner_path" /usr/bin/python3 -I -B -c '
import sys

sys.path.insert(0, sys.argv[1])
from vpn_manager.linux.gum import check_gum, find_gum

result = check_gum(sys.argv[2]) if len(sys.argv) == 3 else find_gum()
raise SystemExit(result.status != "ready")
' "$source_dir/src" "$@" 8>&- 9>&-
}

prepare_gum() {
    # Charmbracelet v0.17.0 release assets, checked against upstream checksums.txt.
    local version=0.17.0 architecture checksum asset
    case "$(dpkg --print-architecture)" in
        amd64) architecture=x86_64; checksum=69ee169bd6387331928864e94d47ed01ef649fbfe875baed1bbf27b5377a6fdb ;;
        arm64) architecture=arm64; checksum=b0b9ed95cbf7c8b7073f17b9591811f5c001e33c7cfd066ca83ce8a07c576f9c ;;
        *)
            echo "No Gum package for this architecture. Install Gum 0.17+ and retry." >&2
            return 1
            ;;
    esac
    asset="gum_${version}_Linux_${architecture}"
    gum_stage=$(mktemp -d /usr/local/lib/.vpn-manager-gum.XXXXXXXX)
    if ! curl -q -fsSL --proto '=https' --proto-redir '=https' --max-time 120 \
            --max-filesize 8388608 --output "$gum_stage/archive" \
            "https://github.com/charmbracelet/gum/releases/download/v$version/$asset.tar.gz"; then
        echo "Gum download failed. Installation unchanged. Check the connection and retry." >&2
        return 1
    fi
    if ! printf '%s  %s\n' "$checksum" "$gum_stage/archive" | sha256sum --check --status; then
        echo "Gum SHA-256 did not match. Installation unchanged. Retry the installer." >&2
        return 1
    fi
    # Extract only the verified executable. No package maintainer scripts are run.
    tar -xOzf "$gum_stage/archive" -- "$asset/gum" > "$gum_stage/gum"
    chmod 0755 "$gum_stage" "$gum_stage/gum"
    if ! gum_ready "$gum_stage/gum"; then
        echo "Gum could not run as the owner. Installation unchanged. Check Gum and retry." >&2
        return 1
    fi
}

# The old bootstrap runs this script from the verified new ZIP.
if [[ $release != source ]] && ! gum_ready; then
    prepare_gum
    keep_gum=true
fi

if ! getent passwd vpn-manager >/dev/null; then
    useradd --system --user-group --home-dir /nonexistent --no-create-home \
        --shell /usr/sbin/nologin vpn-manager
fi
service_account="$(getent passwd vpn-manager)"
if [[ "$(id -u vpn-manager)" -eq 0 || "$(id -u vpn-manager)" -eq "$owner_uid" ||
      "$service_account" != *:/nonexistent:/usr/sbin/nologin ||
      "$(id -gn vpn-manager)" != vpn-manager ]]; then
    echo "Akun layanan vpn-manager sudah dipakai. Periksa akun tersebut sebelum memasang." >&2
    exit 3
fi
if [[ -f "$app_dir/RELEASE" && "$(cat "$app_dir/RELEASE")" == v1.3.0 ]]; then
    echo "Auto Resolve kini bawaan On. v1.3.0 tidak bisa membedakan Off dari belum diatur."
    echo "Monitor akan memeriksa profil yang sudah aktif dan dapat memutus sesi SOCKS5."
    echo "Atur Off kembali setelah update bila profil boleh berbagi IP."
fi
sudoers="$(mktemp /etc/sudoers.d/.vpn-manager.XXXXXX)"
manifest="$(mktemp /var/lib/vpn-manager/.install.XXXXXX)"
printf '%s ALL=(root) NOPASSWD: /usr/local/libexec/vpn-manager-admin\n' "$owner_name" > "$sudoers"
printf 'Defaults!/usr/local/libexec/vpn-manager-admin !log_input, !log_stdin\n' >> "$sudoers"
chmod 0440 "$sudoers"
visudo -cf "$sudoers"
install -d -m 0700 /etc/vpn-manager /etc/vpn-manager/profiles /run/vpn-manager /var/lib/vpn-manager
chmod 0600 /var/lib/vpn-manager/recovery.lock
if [[ ! -e "$settings_file" ]]; then
    settings="$(mktemp /etc/vpn-manager/.settings.XXXXXX)"
    printf '{"owner_uid": %s, "public_access": "automatic"}\n' "$owner_uid" > "$settings"
    mv -T -- "$settings" "$settings_file"
fi

install -d -m 0755 "$app_dir/vpn_manager" /usr/local/bin /usr/local/libexec
installed=(/usr/local/bin/vpn /usr/local/libexec/vpn-manager-admin
           /usr/local/libexec/vpn-manager-worker "$app_dir/nsswitch.conf" /etc/sudoers.d/vpn-manager)
if [[ -n "$gum_stage" ]]; then
    mv -T -- "$gum_stage/gum" "$gum"
fi
if "$keep_gum"; then
    installed+=("$gum")
fi
install -m 0644 "$source_dir/docs/install.sh" "$app_dir/install.sh"
install -m 0644 "$source_dir/scripts/uninstall.sh" "$app_dir/uninstall.sh"
installed+=("$app_dir/install.sh" "$app_dir/uninstall.sh")
for package in vpn_manager vpn_manager/linux vpn_manager/services; do
    install -d -m 0755 "$app_dir/$package"
    for module in "$source_dir/src/$package/"*.py; do
        destination="$app_dir/$package/${module##*/}"
        install -m 0644 "$module" "$destination"
        installed+=("$destination")
    done
done
install -m 0755 "$source_dir/scripts/vpn" /usr/local/bin/vpn
for executable in vpn-manager-admin vpn-manager-worker; do
    install -m 0755 "$source_dir/scripts/$executable" "/usr/local/libexec/$executable"
done
install -m 0644 "$source_dir/systemd/nsswitch.conf" "$app_dir/nsswitch.conf"
# Upgrade an already enabled guard before replacing its failure policy.
units=/etc/systemd/system
guard=vpn-manager-recovery-boot.service
if [[ "$units/network-pre.target.requires/$guard" -ef "$units/$guard" ]]; then
    for manager in NetworkManager.service systemd-networkd.service; do
        directory="$units/$manager.requires"
        if [[ ! "$directory/$guard" -ef "$units/$guard" ]]; then
            mkdir -p -- "$directory"
            ln -sT -- "../$guard" "$directory/$guard"
        fi
    done
fi
for unit in "$source_dir/systemd/"*.service "$source_dir/systemd/"*.timer; do
    destination="$units/${unit##*/}"
    install -m 0644 "$unit" "$destination"
    installed+=("$destination")
done
systemctl daemon-reload

mv -T -- "$sudoers" /etc/sudoers.d/vpn-manager
printf '%s\n' "$release" > "$app_dir/RELEASE"
installed+=("$app_dir/RELEASE")
sha256sum "${installed[@]}" > "$manifest"
mv -T -- "$manifest" /var/lib/vpn-manager/installed.sha256

# Both installer locks are held. Prepare profile storage without changing networking.
/usr/bin/python3 -I -B -c '
import sys

sys.path.insert(0, sys.argv[1])
from vpn_manager import config
from vpn_manager.errors import VpnError
from vpn_manager.services.profiles import ProfileStore

try:
    config.profile_confirmation_key(create=True)
    ProfileStore().migrate()
except (VpnError, OSError):
    raise SystemExit("Profile storage preparation failed. Check storage permissions and retry the installer.") from None
' "$app_dir"

# Migrate existing menu overrides without touching saved rules or starting Direct.
if [[ -f /var/lib/vpn-manager/desktop-launchers.json ]]; then
    timeout 15 runuser -u "$owner_name" -- /usr/local/bin/vpn --refresh-shortcuts 8>&- 9>&-
fi

echo "VPN Manager terpasang. Jalankan vpn doctor untuk memeriksa dependensi."
