#!/bin/bash
# Executed by cloud-init only in the disposable guest.
set -euo pipefail
test "$(cat /var/lib/cloud/data/instance-id)" = vpn-lab
test -f /opt/vpn-lab/tests/vm/setup.sh
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=3 update
apt-get install -y --no-install-recommends docker.io busybox-static iputils-ping python3-rich \
    nftables wireguard-tools openssh-server curl
update-ca-certificates
SUDO_UID=$(id -u ubuntu) bash /opt/vpn-lab/scripts/install.sh
systemctl enable vpn-manager-recovery-boot.service docker.service ssh.service
# Use a fixed address on the independent TAP after provisioning.
touch /etc/cloud/cloud-init.disabled
cat >/etc/systemd/network/01-lab.network <<'NETWORK'
[Match]
MACAddress=52:54:00:12:34:56
[Network]
Address=10.0.2.15/24
Gateway=10.0.2.2
DNS=10.0.2.2
IPv6AcceptRA=no
NETWORK
mkdir -p /etc/systemd/system/serial-getty@ttyS0.service.d
cat >/etc/systemd/system/serial-getty@ttyS0.service.d/lab.conf <<'UNIT'
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin ubuntu --noclear %I 115200 linux
UNIT
# Create a local container image without a registry or any remote scripts.
mkdir -p /tmp/rootfs/bin
cp /usr/bin/busybox /tmp/rootfs/bin/
tar -C /tmp/rootfs -cf - bin | docker import - vpn-lab:local
# Temporary lab diagnostics for synthetic resolver and HTTPS only.
sed -i '/result = run(arguments, check=False, timeout_seconds=CHECK_TIMEOUT_SECONDS + 2)/a\        print(arguments[0], result.returncode, result.stdout[:250], result.stderr[:250], file=open("/run/lab-check", "a"))' /usr/local/lib/vpn-manager/vpn_manager/linux/probes.py
sed -i 's/"--silent", "--proto"/"--silent", "--show-error", "--proto"/' /usr/local/lib/vpn-manager/vpn_manager/linux/probes.py
