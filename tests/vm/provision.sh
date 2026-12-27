#!/bin/bash
set -euo pipefail
umask 077
repo=$PWD
lab=$(mktemp -d)
echo "LAB=$lab" >> "$GITHUB_ENV"
cd "$lab"
image=noble-server-cloudimg-amd64.img
base=https://cloud-images.ubuntu.com/noble/current
curl -fsSL --retry 3 "$base/SHA256SUMS" -o sums
curl -fsSL --retry 3 "$base/$image" -o guest.img
awk -v file="$image" '$2 == "*"file || $2 == file {print $1 "  guest.img"}' sums | sha256sum -c -
qemu-img resize guest.img 10G
ssh-keygen -q -t ed25519 -N '' -f owner
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=api.ipify.org \
    -addext subjectAltName=DNS:api.ipify.org,DNS:*.ipify.org -keyout key.pem -out certificate.pem 2>openssl.log
git -C "$repo" archive HEAD docs/install.sh scripts src systemd tests/vm > vpn.tar
base_ref=HEAD
if [[ ${LAB_SCENARIO:-boot} == public-admin ]]; then base_ref=v1.0.0; fi
if [[ ${LAB_SCENARIO:-boot} == automatic-public-access ]]; then
    base_ref=5ad0d1715927d7ce330b30a92eab003012b7759d
fi
git -C "$repo" archive --format=zip "$base_ref" docs/install.sh scripts src systemd > vpn-manager.zip
git -C "$repo" archive --format=zip HEAD docs/install.sh scripts src systemd > candidate.zip
gum_seed=
if [[ ${LAB_SCENARIO:-boot} == boot || ${LAB_SCENARIO:-boot} == main-controls ]]; then
    # The guest's release fixture serves only VPN Manager assets. Seed the pinned Gum binary.
    gh release download v0.17.0 --repo charmbracelet/gum \
        --pattern gum_0.17.0_Linux_x86_64.tar.gz --output gum.tar.gz
    echo '69ee169bd6387331928864e94d47ed01ef649fbfe875baed1bbf27b5377a6fdb  gum.tar.gz' | sha256sum -c -
    gum_seed="  - path: /root/vpn-lab-gum.tar.gz
    encoding: b64
    content: $(base64 -w0 gum.tar.gz)"
fi
cat > user-data <<EOF2
#cloud-config
ssh_authorized_keys:
  - $(cat owner.pub)
write_files:
  - path: /root/vpn-manager.zip
    encoding: b64
    content: $(base64 -w0 vpn-manager.zip)
  - path: /root/vpn.tar
    encoding: b64
    content: $(base64 -w0 vpn.tar)
  - path: /root/candidate.zip
    encoding: b64
    content: $(base64 -w0 candidate.zip)
  - path: /usr/local/share/ca-certificates/lab.crt
    encoding: b64
    content: $(base64 -w0 certificate.pem)
$gum_seed
runcmd:
  - mkdir -m 755 /opt/vpn-lab
  - mv /root/vpn-manager.zip /opt/vpn-lab/
  - mv /root/candidate.zip /opt/vpn-lab/
  - tar xf /root/vpn.tar -C /opt/vpn-lab
  - bash /opt/vpn-lab/tests/vm/setup.sh ${LAB_UFW:-active} ${LAB_SCENARIO:-boot} && echo LAB_READY > /dev/ttyS0 || echo LAB_FAILED > /dev/ttyS0
  - poweroff
EOF2
echo 'instance-id: vpn-lab' > meta-data
cloud-localds seed.img user-data meta-data
accel=tcg
if [[ -w /dev/kvm ]]; then accel=kvm; fi
echo "QEMU accelerator: $accel"
echo "ACCEL=$accel" >> "$GITHUB_ENV"
if ! timeout 900 qemu-system-x86_64 -accel "$accel" -m 3072 -smp 2 -display none \
    -serial file:setup.log -no-reboot -drive file=guest.img,if=virtio,format=qcow2 \
    -drive file=seed.img,if=virtio,format=raw -nic user,model=virtio-net-pci,mac=52:54:00:12:34:56 ||
    ! grep -q '^LAB_READY' setup.log; then
    grep -Ei 'fail|error|unable|denied|not found|^E:|^W:|LAB_' setup.log | tail -35
    exit 1
fi

# Fetch pinned lab binaries before the runner loses external connectivity.
if [[ ${LAB_UFW:-active} == inactive ]]; then
    curl -fsSL --retry 3 https://pkgs.tailscale.com/stable/tailscale_1.106.6_amd64.tgz -o ts.tgz
    curl -fsSL --retry 3 https://github.com/juanfont/headscale/releases/download/v0.29.9/headscale_0.29.9_linux_amd64 -o headscale
    sha256sum -c <<'SUMS'
c5913f5e0ffe507759df6bdc318c6668b808dd798dd48ccdb085403c3b702eb7  ts.tgz
b40becb5d94675a05fa7ec11a5ccd0c5c92ecaf03aee80afd3b0c05ef1cfe746  headscale
SUMS
    chmod 700 headscale
    tar xzf ts.tgz --strip-components=1 --wildcards '*/tailscale' '*/tailscaled' '*/systemd/tailscaled.service'
    cp "$repo/tests/vm/headscale.yaml" config.yaml
    openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=lab \
        -addext subjectAltName=IP:10.0.2.2 -keyout control.key -out control.crt 2>control.log
    chmod 755 tailscale tailscaled
    tar cf mesh.tar tailscale tailscaled control.crt systemd/tailscaled.service
fi
