"""Measure Gum navigation in a PTY against a deterministic-cost simulated backend."""

import argparse
import statistics
import tempfile
import time
from collections import defaultdict
from math import ceil
from pathlib import Path

from test_menu_pty import GumSession

from vpn_manager.menu import Menu
from vpn_manager.menu_terminal import Terminal

DOWN = b"\x1b[B"
UP = b"\x1b[A"
ENTER = b"\r"
ESC = b"\x1b"
CURSOR = "› ".encode()


def child(count: int, events: str) -> None:
    with Path(events).open("a", buffering=1) as trace:

        def event(kind, count=1, duration=0):
            print(kind, count, duration, file=trace)

        class MeasuredTerminal(Terminal):
            def _widget(self, arguments, **kwargs):
                event("gum")
                return super()._widget(arguments, **kwargs)

        active = False
        label = "Lab profile"

        def row(index):
            online = index != 1 or active
            port = 1080 + index
            address = f"192.0.2.{index}" if online else None
            return {
                "profile": f"vpn{index:02d}",
                "health_config_id": f"lab-profile-{index}",
                "label": label if index == 1 else "Lab profile",
                "state": "healthy" if online else "inactive",
                "proxy_port": port,
                "proxy": f"socks5://127.0.0.1:{port}",
                "proxy_unit": "active" if online else "inactive",
                "tunnel_unit": "active" if online else "inactive",
                "tunnel_link": "up" if online else "down",
                "public_ip": address,
                "tunnel_public_ip": address,
                "proxy_public_ip": address,
                "desired_up": online,
                "is_connected": online,
                "checked_at": "2026-01-01T00:00:00+00:00",
                "route_protected": online,
                "dns_check": "passed" if online else "unknown",
                "proxy_dns_check": "passed" if online else "unknown",
                "ready": online,
                "reasons": [],
                "duplicates": [],
            }

        def network(profiles, seconds):
            start = time.monotonic_ns()
            time.sleep(seconds)
            event("network", profiles, time.monotonic_ns() - start)

        def route(options, args):
            nonlocal active, label
            event("admin")
            time.sleep(0.025)
            if args == ["status"]:
                network(count, ceil(count / 4) * 0.035)
                return {"profiles": [row(index) for index in range(1, count + 1)]}, 0
            if args == ["public-access", "show"]:
                return {"public_access": "disabled"}, 0
            if args == ["keys", "list"]:
                time.sleep(count * 0.002)
                return {
                    "keys": [{"name": "Lab key", "public_key": "key-id", "profiles": ["vpn01"]}]
                }, 0
            metadata = {
                "profile": "vpn01",
                "health_config_id": "lab-profile-1",
                "label": label,
                "proxy_port": 1081,
                "endpoint": "wg.example.org:51820",
                "key_name": "Lab key",
                "autostart": None,
                "autostart_armed": False,
                "reconnect": "monitoring" if active else "idle",
                "reconnect_attempts": 0,
            }
            if args == ["menu-data", "profile", "info", "vpn01"]:
                return metadata, 0
            if args[:5] == ["menu-data", "profile", "label", "vpn01", "--"]:
                label = args[5]
                return {"profile": "vpn01", "label": label, "proxy_port": 1081}, 0
            if args == ["menu-data", "profile", "up", "vpn01"]:
                network(1, 0.285)
                active = True
                return row(1), 0
            raise AssertionError(args)

        ui = MeasuredTerminal.open(no_color=True)
        with ui.screen():
            Menu(ui, route, lambda args, data: route(None, args), lambda path: b"").run()


def sample(count: int, events: Path):
    events.write_text("")
    start = time.monotonic_ns()
    with GumSession(f"from benchmark_menu import child; child({count}, {str(events)!r})") as pty:
        dashboard = CURSOR + b"vpn01"
        pty.expect(dashboard)
        offset = 0
        measurements = {}

        def record(name, start):
            nonlocal offset
            elapsed = time.monotonic_ns() - start
            lines = events.read_text().splitlines()
            counts = defaultdict(int)
            for line in lines[offset:]:
                kind, number, nanos = line.split()
                counts[kind] += int(number)
                counts["network_ns"] += int(nanos)
            offset = len(lines)
            measurements[name] = (
                elapsed / 1e6,
                counts["admin"],
                counts["network"],
                counts["gum"],
                counts["network_ns"] / 1e6,
            )

        def measure(name, input_bytes, ready):
            start = time.monotonic_ns()
            pty.send(input_bytes)
            pty.expect(CURSOR + ready)
            record(name, start)

        def move(keys, label):
            nonlocal offset
            pty.send(keys)
            pty.expect(CURSOR + label)
            offset = len(events.read_text().splitlines())

        record("Startup", start)
        measure("Profile first", ENTER, b"Connect")
        measure("Profile Esc", ESC, b"vpn01")
        measure("Profile revisit", ENTER, b"Connect")
        move(DOWN * 9, b"Back")
        measure("Profile Back", ENTER, b"vpn01")
        extra = int(count > 8)
        for suffix in ("first", "revisit"):
            move(DOWN * (count + extra + 4), b"Diagnostics")
            measure(f"Diagnostics {suffix}", ENTER, b"Check VPN health")
            move(ESC, b"vpn01")
            move(DOWN * (count + extra + 2), b"Private keys")
            measure(f"Private keys {suffix}", ENTER, b"Lab key")
            move(ESC, b"vpn01")
        move(DOWN * (count + extra + 5), b"Refresh")
        measure("Refresh", ENTER, b"vpn01")
        move(ENTER, b"Connect")
        move(DOWN * 3, b"Edit label")
        pty.send(ENTER)
        pty.expect(b"Lab profile")
        offset = len(events.read_text().splitlines())
        measure("Save label", b"x\r", b"Edit label")
        move(UP * 3, b"Connect")
        measure("Connect result", ENTER, b"Back")
        measure("Connect result Back", ENTER, b"Disconnect")
        move(ESC, b"vpn01")
        pty.send(ESC)
        return measurements


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--profiles", type=int, nargs="+", default=[6, 10, 25, 50])
    options = parser.parse_args()
    print("profiles,path,n,median_ms,p95_ms,admin,profiles_checked,gum,network_median_ms")
    with tempfile.TemporaryDirectory() as directory:
        for count in options.profiles:
            results = defaultdict(list)
            for _ in range(options.samples):
                for path, data in sample(count, Path(directory) / "events").items():
                    results[path].append(data)
            for path, rows in results.items():
                elapsed, admin, checks, gum, network = zip(*rows, strict=True)
                p95 = sorted(elapsed)[ceil(0.95 * len(rows)) - 1]
                print(
                    f"{count},{path},{len(rows)},{statistics.median(elapsed):.1f},{p95:.1f},"
                    f"{statistics.median(admin):g},{statistics.median(checks):g},"
                    f"{statistics.median(gum):g},{statistics.median(network):.1f}",
                    flush=True,
                )


if __name__ == "__main__":
    main()
