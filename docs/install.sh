#!/bin/bash
# Keep the entire bootstrap in one block so a truncated pipe cannot start it.
(
set -euo pipefail
owner_path="$PATH"
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
if (( EUID == 0 || $# != 0 )); then
    echo "Jalankan tanpa sudo dari akun pemilik, tanpa argumen." >&2
    exit 2
fi
. /etc/os-release
if [[ $ID != ubuntu || $VERSION_ID != 24.04 || ! -d /run/systemd/system ]]; then
    echo "Diperlukan Ubuntu 24.04 dengan systemd." >&2
    exit 1
fi
for tool in curl python3 sudo; do
    command -v "$tool" >/dev/null || { echo "Pasang $tool dahulu." >&2; exit 1; }
done
work=$(mktemp -d /tmp/vpn-manager.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
echo "Memeriksa rilis stabil VPN Manager…"
/usr/bin/python3 -I - <<'PY'
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import zipfile

repo = "milyarderpro/vpnku"


def download(url):
    return subprocess.check_output([
        "/usr/bin/curl", "-q", "-fsSL", "--proto", "=https", "--proto-redir",
        "=https", "--max-time", "120", "--max-filesize", "8388608", url,
    ])


def unpack(release):
    tag = release["tag_name"]
    if (release["draft"] or release["prerelease"]
            or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag)):
        raise ValueError("Invalid release")
    asset, = [a for a in release["assets"] if a["name"] == "vpn-manager.zip"]
    digest = asset["digest"]
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        raise ValueError("Invalid digest")
    data = download(f"https://github.com/{repo}/releases/download/{tag}/vpn-manager.zip")
    if "sha256:" + hashlib.sha256(data).hexdigest() != digest:
        raise SystemExit("SHA-256 tidak cocok. Instalasi dibatalkan.")
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        if sum(item.file_size for item in package.infolist()) > 32 * 1024**2:
            raise ValueError("Package too large")
        for item in package.infolist():
            path = Path(item.filename)
            if (not path.parts or ".." in path.parts
                    or path.parts[0] not in {"docs", "scripts", "src", "systemd"}):
                raise ValueError("Invalid path")
        manifest = "scripts/release-files.txt"
        required = set(package.read(manifest).decode("utf-8").splitlines())
        essential = {"scripts/install.sh", "scripts/uninstall.sh", "scripts/vpn",
                     "scripts/vpn-manager-admin", "scripts/vpn-manager-worker",
                     "docs/install.sh", "src/vpn_manager/cli.py", "systemd/nsswitch.conf",
                     "systemd/vpn-manager-recovery-boot.service"}
        files = [item for item in package.infolist() if not item.is_dir()]
        expected = required | {manifest}
        if (not essential <= required or len(files) != len(expected)
                or {item.filename for item in files} != expected
                or any(not item.file_size for item in files)):
            raise ValueError("Incomplete package")
        package.extractall()
    Path("RELEASE").write_text(tag + "\n")
    print(f"VPN Manager {tag} · SHA-256 OK")


try:
    unpack(json.loads(download(f"https://api.github.com/repos/{repo}/releases/latest")))
except (KeyError, TypeError, OSError, ValueError, subprocess.CalledProcessError,
        zipfile.BadZipFile, RuntimeError):
    raise SystemExit("Rilis stabil atau paket valid belum tersedia. Periksa GitHub Releases dan koneksi.")
PY

release=$(cat RELEASE)
current=/usr/local/lib/vpn-manager/RELEASE
if [[ -f $current ]] && grep -q '^v' "$current" &&
    dpkg --compare-versions "$(cut -c2- "$current")" gt "${release#v}"; then
    echo "Versi terpasang lebih baru. Downgrade dibatalkan." >&2
    exit 1
fi
missing=()
for pkg in python3-rich iproute2 wireguard-tools nftables microsocks; do
    if [[ $(dpkg-query -W -f='${db:Status-Status}' "$pkg" 2>/dev/null) != installed ]]; then
        missing+=("$pkg")
    fi
done
if (( ${#missing[@]} )); then
    if [[ -e /usr/local/bin/vpn ]]; then
        echo "Update dihentikan. Periksa dependensi yang kurang: ${missing[*]}" >&2
        exit 1
    fi
    sudo apt-get update
    sudo apt-get install --no-remove --no-install-recommends "${missing[@]}" </dev/tty
fi
PATH="$owner_path" /bin/bash scripts/install.sh
PATH="$owner_path" /usr/local/bin/vpn doctor
)
