import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from threading import Barrier
from unittest.mock import patch

from vpn_manager import cli
from vpn_manager.linux import systemd


class TerminalOutputTests(unittest.TestCase):
    def setUp(self):
        self.row = {
            "profile": "vpn01",
            "label": "US LTM",
            "state": "healthy",
            "ready": True,
            "tunnel_unit": "active",
            "proxy_unit": "active",
            "proxy_port": 1081,
            "public_ip": "203.0.113.21",
            "proxy": "socks5://127.0.0.1:1081",
            "dns_check": "passed",
            "proxy_dns_check": "passed",
            "uniqueness": "verified",
        }
        self.status = {
            "profiles": [self.row],
            "host_ip_check": {"state": "not_checked"},
            "host_network_status": "unverified",
        }

    def render(self, command, data, code=0, width=80, tty=False):
        capture = io.StringIO()
        capture.isatty = lambda: tty
        with (
            patch.dict(os.environ, COLUMNS=str(width)),
            redirect_stdout(capture),
            redirect_stderr(capture),
            patch.object(cli, "_call_admin", return_value=(data, code)),
        ):
            self.assertEqual(cli.main(command.split()), code)
        return capture.getvalue()

    def test_status_compact_verbose_and_json(self):
        compact = self.render("status", self.status)
        self.assertIn("No duplicates", compact)
        self.assertNotIn("Handshake", compact)
        self.assertNotIn("\033", compact)
        self.assertIn("Handshake", self.render("status --verbose", self.status))
        raw = self.render("--verbose status --no-color --json", self.status)
        self.assertEqual(json.loads(raw), {"schema_version": 1, **self.status})

    def test_public_admin_list_summarizes_automatic_even_with_saved_grants(self):
        grant = {
            "service": "ssh",
            "address": "10.1.2.9",
            "port": 22,
            "uplink": "eth0",
            "sources": ["198.51.100.3/32"],
        }
        for grants in ([], [grant]):
            with self.subTest(grants=grants):
                payload = {"public_access": "automatic", "public_admin": grants}
                if grants:
                    payload["warning"] = "Saved grants apply only in Restricted mode."
                output = self.render("public-admin list", payload)
                self.assertEqual(
                    output.splitlines(),
                    [
                        "Public Access  Automatic",
                        "All eligible TCP/UDP services",
                    ],
                )
                raw = self.render("public-admin list --json", payload)
                self.assertEqual(json.loads(raw), {"schema_version": 1, **payload})

    def test_terminal_width_does_not_truncate_proxy_or_ip(self):
        self.row.update(
            profile="abcdefghijk",
            label="long" * 20,
            public_ip="123.123.123.123",
            proxy="socks5://127.0.0.1:65535",
            proxy_port=65535,
            state="connecting",
        )
        for width in (32, 48, 56, 68, 80, 120):
            with self.subTest(width=width):
                for command, key in (("status", "public_ip"), ("proxy list", "proxy")):
                    out = self.render(command, self.status, width=width)
                    self.assertIn(self.row[key], out)
                    self.assertIn(self.row["profile"], out)
                    self.assertNotIn("\033", out)

    def test_no_color_and_literal_label(self):
        self.row["label"] = "[red]test"
        out = self.render("list --no-color", self.status, tty=True)
        self.assertNotIn("\033", out)
        self.assertIn("[red]test", out)
        with patch.dict(os.environ, NO_COLOR="1"):
            self.assertNotIn("\033", self.render("status", self.status, tty=True))

    def test_down_and_up(self):
        down = dict(self.row, state="inactive", ready=False, proxy_unit="inactive")
        self.assertEqual(self.render("down vpn01", down).strip(), "✓ vpn01 disconnected")
        self.assertIn(self.row["proxy"], self.render("up vpn01", self.row))
        down["reasons"] = ["dns_failed"]
        self.assertIn("dns failed", self.render("up vpn01", down))
        self.assertNotIn("✓", self.render("up vpn01", down))

    def test_duplicate_resolution_shows_gate_and_retry(self):
        payload = {
            "profile": "vpn01",
            "auto_resolve_duplicate_ip": {
                "enabled": True,
                "status": "blocked",
                "attempts": 4,
                "duplicates": ["vpn02"],
                "reason": "duplicate_ip",
                "next_retry": "2026-12-27T14:00:00+00:00",
            },
        }
        output = self.render("auto-resolve-duplicate-ip vpn01 status", payload)
        self.assertIn("Auto Resolve Duplicate IP On", output)
        self.assertIn("Blocked with vpn02", output)
        self.assertRegex(output, r"IP attempts +4")
        self.assertRegex(output, r"IP reason +duplicate ip")
        self.assertIn("IP retry", output)

    def test_host_mismatch_keeps_the_observed_address_visible(self):
        check = self.status["host_ip_check"]
        check.update(public_ip="9.9.9.9", state="mismatch")
        self.assertIn("9.9.9.9 (VPN mismatch)", self.render("status --host-ip", self.status, 1))
        check.update(state="failed")
        self.assertIn("VPN IP unverified", self.render("status --host-ip", self.status, 1))

    def test_failed_checks_stay_visible(self):
        self.status["host_ip_check"]["state"] = "failed"
        self.assertIn("Check failed", self.render("status --host-ip", self.status, 1))
        self.status["duplicate_check"] = {
            "state": "duplicate",
            "duplicate_profiles": ["vpn01"],
            "unverified_profiles": ["test"],
        }
        out = self.render("check --duplicates", self.status, 1)
        self.assertIn("Duplicate", out)
        self.assertIn("Unverified", out)

    def test_logs_merge_units_by_time_and_keep_json_compatible(self):
        ready = Barrier(3)

        def read(unit):
            ready.wait(timeout=2)
            return {
                "network": [(1704326400000000, "VPN Manager: jaringan dibersihkan.")],
                "proxy": [(1704153600000000, "VPN Manager: proxy siap.")],
                "socks": [],
            }[unit]

        with patch.object(systemd, "_events", side_effect=read):
            entries = systemd.timeline(("network", "proxy", "socks"))
        with patch(
            "vpn_manager.output._time", side_effect=["2024-01-02 00:00:00", "2024-01-04 00:00:00"]
        ):
            out = self.render("logs vpn01", {"profile": "vpn01", "entries": entries})
        self.assertLess(out.index("Listening"), out.index("Disconnected"))
        self.assertIn("2024-01-02", out)
        self.assertIn("2024-01-04", out)
        self.assertIn("INFO", out)
        data = {"events": ["VPN Manager: proxy siap."]}
        self.assertEqual(
            json.loads(self.render("logs vpn01 --json", data))["events"], data["events"]
        )

    def test_error_and_recovery_hint(self):
        error = {"message": "Pemulihan vpn01 belum selesai. Jalankan vpn down vpn01."}
        out = self.render("list", error, code=4)
        self.assertIn("Recovery pending", out)
        self.assertIn("vpn down vpn01", out)
        machine = self.render("list --json", error, code=4)
        self.assertEqual(json.loads(machine)["message"], error["message"])

    def test_repeated_events_limited_and_verbose_shows_all(self):
        data = {
            "profile": "vpn01",
            "entries": [(1000000, "Proxy", "VPN Manager: proxy siap.")] * 15,
        }
        self.assertEqual(self.render("logs vpn01", data).count("Listening"), 12)
        self.assertEqual(self.render("logs vpn01 --verbose", data).count("Listening"), 15)
