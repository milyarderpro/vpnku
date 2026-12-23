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
    -addext subjectAltName=DNS:api.ipify.org -keyout key.pem -out certificate.pem 2>openssl.log
git -C "$repo" archive HEAD scripts src systemd tests/vm > vpn.tar
cat > user-data <<EOF2
#cloud-config
ssh_authorized_keys:
  - $(cat owner.pub)
write_files:
  - path: /root/vpn.tar
    encoding: b64
    content: $(base64 -w0 vpn.tar)
  - path: /usr/local/share/ca-certificates/lab.crt
    encoding: b64
    content: $(base64 -w0 certificate.pem)
runcmd:
  - mkdir /opt/vpn-lab
  - tar xf /root/vpn.tar -C /opt/vpn-lab
  - bash /opt/vpn-lab/tests/vm/setup.sh && echo LAB_READY > /dev/ttyS0 || echo LAB_FAILED > /dev/ttyS0
  - poweroff
EOF2
echo 'instance-id: vpn-lab' > meta-data
cloud-localds seed.img user-data meta-data
accel=tcg
if [[ -w /dev/kvm ]]; then accel=kvm; fi
echo "QEMU accelerator: $accel"
echo "ACCEL=$accel" >> "$GITHUB_ENV"
if ! timeout 720 qemu-system-x86_64 -accel "$accel" -m 3072 -smp 2 -display none \
    -serial file:setup.log -no-reboot -drive file=guest.img,if=virtio,format=qcow2 \
    -drive file=seed.img,if=virtio,format=raw -nic user,model=virtio-net-pci,mac=52:54:00:12:34:56 ||
    ! grep -q '^LAB_READY' setup.log; then
    grep -Ei 'fail|error|unable|denied|not found|^E:|^W:|LAB_' setup.log | tail -35
    exit 1
fi
