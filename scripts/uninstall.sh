#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin

script="$(realpath -- "${BASH_SOURCE[0]}")"
data_home="${XDG_DATA_HOME:-}"
if (( EUID == 0 && $# == 2 )) && [[ $1 == --desktop-data-home ]]; then
    data_home="$2"
    shift 2
fi
if (( $# != 0 )); then
    echo "Usage: bash scripts/uninstall.sh" >&2
    exit 2
fi
if (( EUID != 0 )); then
    exec sudo -- /bin/bash "$script" --desktop-data-home "$data_home"
fi

app=/usr/local/lib/vpn-manager
state=/var/lib/vpn-manager
runtime=/run/vpn-manager
manifest="$state/installed.sha256"
units=/etc/systemd/system
guard=vpn-manager-recovery-boot.service
if [[ ! -f "$manifest" ]]; then
    echo "No managed installation manifest. Install this release first if upgrading from an older version."
    exit 0
fi
owner=$(/usr/bin/python3 -I -B -c '
import sys
sys.path.insert(0, "/usr/local/lib/vpn-manager")
from vpn_manager.config import owner_uid
print(owner_uid())
')
if [[ -n "${SUDO_UID:-}" && "$SUDO_UID" != "$owner" ]]; then
    echo "Only the VPN Manager owner may uninstall." >&2
    exit 3
fi
mkdir -p -m 0700 "$runtime"
exec 9>>"$runtime/changes.lock"
exec 8>>"$state/recovery.lock"
if ! flock -n 9 || ! flock -n 8 || [[ -e "$state/recovery.json" ]]; then
    echo "VPN recovery pending or busy. Resolve it before uninstalling." >&2
    exit 4
fi
/usr/bin/python3 -I -B -c '
import sys

sys.path.insert(0, sys.argv[1])
from vpn_manager.errors import VpnError
from vpn_manager.services.exclusions import require_no_desktop_launchers

try:
    require_no_desktop_launchers(sys.argv[2])
except (KeyError, OSError, VpnError) as error:
    message = str(error) if isinstance(error, VpnError) else "Desktop launchers could not be verified."
    print(message, file=sys.stderr)
    raise SystemExit(1) from None
' "$(dirname -- "$(dirname -- "$script")")/src" "$data_home"

if [[ -e "$state/main.json" || -e "$runtime/direct.json" || -e "$state/direct-forward.json" ]]; then
    echo "Release main protection explicitly from the local console before uninstalling." >&2
    exit 1
fi
if ! sha256sum --check --status "$manifest"; then
    echo "Installed files changed. Review them before uninstalling." >&2
    exit 1
fi

shopt -s nullglob
profile='[a-z0-9][a-z0-9-]{0,10}'
for link in "$units"/timers.target.wants/vpn-manager-auto@*.timer; do
    unit=${link##*/}
    if [[ "$unit" =~ ^vpn-manager-auto@($profile)\.timer$ &&
          -L "$link" && "$(readlink -f -- "$link")" == "$units/vpn-manager-auto@.timer" ]]; then
        systemctl disable "$unit"
    fi
done
# Match exact instance forms. Leave third-party units, policies and services alone.
inventory=$(systemctl list-units --all --plain --no-legend --no-pager 'vpn-manager*')
while read -r unit _; do
    if [[ "$unit" =~ ^vpn-manager-auto@($profile)\.(timer|service)$ ||
          "$unit" =~ ^vpn-manager-recovery@[0-9a-f]{32}\.(timer|service)$ ||
          "$unit" =~ ^vpn-manager-direct-cleanup@vpd[0-9a-f]{12}\.service$ ]]; then
        systemctl stop "$unit"
    fi
done <<< "$inventory"
while read -r unit _; do
    if [[ "$unit" =~ ^vpn-manager(-proxy|-socks)?@($profile)\.service$ ]]; then
        systemctl stop "$unit"
    fi
done <<< "$inventory"

# A failed service can still have an ownership marker. Reuse the worker's
# inode and interface-alias checks to finish cleanup without touching foreign links.
for marker in "$runtime"/vpm-*.json; do
    name=${marker##*/vpm-}
    name=${name%.json}
    if [[ "$name" =~ ^$profile$ ]]; then
        /usr/local/libexec/vpn-manager-worker network-down "$name"
    fi
done
for link in /etc/netns/vpm-*; do
    name=${link##*/vpm-}
    if [[ "$name" =~ ^$profile$ && -L "$link" &&
          "$(readlink -- "$link")" == "$runtime/vpm-$name.dns" ]]; then
        rm -- "$link"
    fi
done
for marker in "$runtime"/*.wanted "$runtime"/*.proxy "$runtime"/vpm-*.retry.json; do
    file=${marker##*/}
    if [[ "$file" =~ ^$profile\.(wanted|proxy)$ || "$file" =~ ^vpm-$profile\.retry\.json$ ]]; then
        rm -- "$marker"
    fi
done
systemctl stop vpn-manager-recovery-lan.service
systemctl disable "$guard"
# Dropping the Requires links must reach the manager before stopping the
# guard, otherwise systemd can also stop the running network manager.
systemctl daemon-reload
dependencies=$(systemctl show --property=RequiredBy,BoundBy,ConsistsOf,PropagatesStopTo \
    --value "$guard")
while read -r -a names; do
    for unit in "${names[@]}"; do
        if [[ "$unit" != vpn-manager-recovery-lan.service ]]; then
            echo "A systemd unit still depends on the VPN Manager boot guard." >&2
            exit 1
        fi
    done
done <<< "$dependencies"
systemctl stop "$guard"

while read -r checksum file; do
    rm -- "$file"
done < "$manifest"
rmdir "$app/vpn_manager/linux" "$app/vpn_manager/services" "$app/vpn_manager" "$app" 2>/dev/null || true
systemctl daemon-reload
rm -- "$manifest"
echo "VPN Manager uninstalled. Profiles and saved settings were kept."
