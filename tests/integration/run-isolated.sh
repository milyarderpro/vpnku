#!/bin/bash
set -euo pipefail

repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
test_bin="${VPN_MANAGER_TEST_BIN_DIR:-/usr/bin}"
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=api.ipify.org \
    -addext subjectAltName=DNS:api.ipify.org -keyout "$scratch/key.pem" \
    -out "$scratch/certificate.pem" 2>"$scratch/openssl.log"

# Mounts, loopback, WireGuard links, DNS and firewall are created only after unshare succeeds.
unshare --user --map-root-user --mount --net --fork --propagation private \
    /bin/bash -euc '
        mount -t tmpfs -o mode=755 tmpfs /run
        mount -t tmpfs -o mode=755 tmpfs /etc
        cp "$1/systemd/nsswitch.conf" /etc/nsswitch.conf
        : > /etc/resolv.conf
        mkdir -p /etc/ssl/certs
        cp "$2/certificate.pem" /etc/ssl/certs/ca-certificates.crt
        export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$1/src"
        exec python3 -u "$1/tests/integration/kernel_isolation.py" "$2" "$3" "${@:4}"
    ' vpn-manager-test "$repo" "$scratch" "$test_bin" "$@"
