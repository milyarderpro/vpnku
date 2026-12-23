"""A two-node TUN fixture for the lab's Tailscale addresses and fwmark."""

import fcntl
import os
import select
import socket
import struct
import subprocess
import sys
from pathlib import Path


def main():
    guest = sys.argv[1] == "guest"
    if guest:
        assert Path("/var/lib/cloud/data/instance-id").read_text().strip() == "vpn-lab"
    else:
        assert {name for _, name in socket.if_nameindex()} == {"lo", "tap0"}
        assert not subprocess.check_output(["ip", "-4", "route", "show", "default"])
    ours, theirs = ("10.0.2.15", "10.0.2.2") if guest else ("10.0.2.2", "10.0.2.15")
    local, peer = ("100.64.10.1", "100.64.10.2") if guest else ("100.64.10.2", "100.64.10.1")
    tun = os.open("/dev/net/tun", os.O_RDWR)
    fcntl.ioctl(tun, 0x400454CA, struct.pack("16sH22x", b"tailscale0", 0x1001))

    def ip(*args):
        subprocess.run(["ip", *args], check=True)

    ip("link", "set", "tailscale0", "mtu", "1280", "up")
    ip("addr", "add", local + "/32", "dev", "tailscale0", "noprefixroute")
    route = ["route", "add", peer + "/32", "dev", "tailscale0", "src", local]
    if guest:
        ip(*route, "table", "52")
        for priority, rule in [
            ("5210", ("lookup", "main")),
            ("5230", ("lookup", "default")),
            ("5250", ("unreachable",)),
        ]:
            ip("-4", "rule", "add", "pref", priority, "fwmark", "0x80000/0xff0000", *rule)
        ip("-4", "rule", "add", "pref", "5270", "lookup", "52")
    else:
        ip(*route)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as transport:
        if guest:
            transport.setsockopt(socket.SOL_SOCKET, socket.SO_MARK, 0x80000)
        transport.bind((ours, 41641))
        while True:
            ready, _, _ = select.select([tun, transport], [], [])
            if tun in ready:
                transport.sendto(os.read(tun, 1400), (theirs, 41641))
            if transport in ready:
                packet, source = transport.recvfrom(1400)
                if source == (theirs, 41641):
                    os.write(tun, packet)


if __name__ == "__main__":
    main()
