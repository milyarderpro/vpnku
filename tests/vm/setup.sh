#!/bin/bash
# Executed by cloud-init only in the disposable guest.
set -euo pipefail
test "$(cat /var/lib/cloud/data/instance-id)" = vpn-lab
test -f /opt/vpn-lab/tests/vm/setup.sh
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=3 update
apt-get install -y --no-install-recommends docker.io conntrack busybox-static iputils-ping python3-rich \
    nftables wireguard-tools openssh-server curl ufw \
    xrdp xorgxrdp xserver-xorg-core xfce4-session xfwm4 xfce4-panel dbus-x11 xauth x11-utils libgtk-3-bin
if [[ ${1:-active} == inactive && ${2:-boot} =~ ^(boot|direct-docker)$ ]]; then
    apt-get install -y --no-install-recommends gnupg
    # Scope APT trust to Google's Chrome repository and verify the primary key.
    curl -fsSL --retry 3 https://dl.google.com/linux/linux_signing_key.pub -o /root/chrome-signing.pub
    export GNUPGHOME=/root/chrome-gnupg
    install -d -m 0700 "$GNUPGHOME"
    gpg --batch --import /root/chrome-signing.pub
    gpg --batch --export EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 >/usr/share/keyrings/lab-chrome.gpg
    test -s /usr/share/keyrings/lab-chrome.gpg
    unset GNUPGHOME
    echo 'deb [arch=amd64 signed-by=/usr/share/keyrings/lab-chrome.gpg] https://dl.google.com/linux/chrome/deb/ stable main' \
        >/etc/apt/sources.list.d/google-chrome.list
    apt-get -o Acquire::Retries=3 update
    apt-get install -y --no-install-recommends google-chrome-stable libnss3-tools xdotool
    google-chrome-stable --version
    # One real launcher at the left edge of the top panel on the XRDP display.
    panel=/home/ubuntu/.config/xfce4
    mkdir -p "$panel/panel/launcher-1" "$panel/xfconf/xfce-perchannel-xml"
    cp /usr/share/applications/google-chrome.desktop "$panel/panel/launcher-1/123.desktop"
    cat >"$panel/xfconf/xfce-perchannel-xml/xfce4-panel.xml" <<'PANEL'
<channel name="xfce4-panel" version="1.0">
  <property name="configver" type="int" value="2"/>
  <property name="panels" type="array">
    <value type="int" value="1"/>
    <property name="panel-1" type="empty">
      <property name="position" type="string" value="p=6;x=0;y=0"/>
      <property name="length" type="uint" value="100"/>
      <property name="position-locked" type="bool" value="true"/>
      <property name="size" type="uint" value="36"/>
      <property name="plugin-ids" type="array"><value type="int" value="1"/></property>
    </property>
  </property>
  <property name="plugins" type="empty">
    <property name="plugin-1" type="string" value="launcher">
      <property name="items" type="array"><value type="string" value="123.desktop"/></property>
    </property>
  </property>
</channel>
PANEL
    chown -R ubuntu:ubuntu /home/ubuntu/.config
fi
adduser xrdp ssl-cert
sed -i 's/^autorun=$/autorun=Xorg/' /etc/xrdp/xrdp.ini
systemctl disable --now xrdp.service xrdp-sesman.service
update-ca-certificates
if [[ -f /root/vpn-lab-gum.tar.gz ]]; then
    tar -xOzf /root/vpn-lab-gum.tar.gz gum_0.17.0_Linux_x86_64/gum > /usr/local/bin/gum
    chmod 0755 /usr/local/bin/gum
fi
unshare --mount --propagation private bash /opt/vpn-lab/tests/vm/release.sh
# Exercise the service on boot, reload and stop using only fixture tables.
cat >/etc/nftables.conf <<'NFT'
destroy table inet vpn_lab_external
destroy table inet vpn_lab_reload
table inet vpn_lab_external {}
NFT
install -d /etc/systemd/system/nftables.service.d
cat >/etc/systemd/system/nftables.service.d/lab.conf <<'UNIT'
[Service]
ExecStop=
ExecStop=/usr/sbin/nft destroy table inet vpn_lab_external
UNIT
systemctl daemon-reload
systemctl enable vpn-manager-recovery-boot.service nftables.service ssh.service
systemctl disable docker.service docker.socket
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
cp /usr/bin/busybox /usr/bin/ping /tmp/rootfs/bin/
# iputils supports explicit ICMP identifiers. Include its local runtime libraries.
ldd /usr/bin/ping | awk '{for (i=1; i<=NF; i++) if ($i ~ /^\//) print $i}' |
    xargs cp -L --parents -t /tmp/rootfs
tar -C /tmp/rootfs -cf - . | docker import - vpn-lab:local

# Session variables come from a real xrdp-sesman Xorg session.
cat >/home/ubuntu/.xsession <<'SESSION'
#!/bin/sh
umask 077
printf '%s\n' "$DISPLAY" "${XAUTHORITY:-$HOME/.Xauthority}" > "$HOME/lab-desktop"
exec xfce4-session
SESSION
chown ubuntu:ubuntu /home/ubuntu/.xsession
chmod 0700 /home/ubuntu/.xsession
cat >/etc/systemd/system/lab-mesh.service <<'UNIT'
[Unit]
Wants=network-online.target
After=network-online.target
[Service]
ExecStart=/usr/bin/python3 /opt/vpn-lab/tests/vm/mesh.py guest
[Install]
WantedBy=multi-user.target
UNIT
