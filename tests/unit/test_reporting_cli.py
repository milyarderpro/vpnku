import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager import admin, cli, config
from vpn_manager.linux import main_guard, probes, systemd
from vpn_manager.services import connections, duplicate_ip, health
from vpn_manager.services.profiles import ProfileStore


class ReportingCLITests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.runtime = Path(temporary)
        self.store = ProfileStore(self.runtime)
        self.reports = {}
        self.enterContext(
            patch.multiple(
                config,
                RUNTIME_DIR=self.runtime,
                STATE_DIR=self.runtime,
                LOCK_FILE=self.runtime / "changes.lock",
            )
        )
        self.enterContext(patch.object(admin, "check_owner"))
        self.enterContext(patch.object(admin, "ProfileStore", return_value=self.store))
        self.enterContext(patch.object(health, "measure", side_effect=self.measure))
        self.enterContext(patch.object(cli, "_call_admin", side_effect=self.call_admin))

    def profile(self, name, key, address, *, desired=True, unit="active"):
        self.store.add(name, wireguard_fixture(key), "", None)
        self.reports[name] = {
            "profile": name,
            "public_ip": address,
            "ready": bool(address),
            "tunnel_unit": unit,
            "tunnel_link": "up" if unit == "active" else "down",
            "desired_up": desired,
            "reasons": []
            if address
            else ["tunnel_ip_unverified" if desired else "tunnel_inactive"],
        }

    def measure(self, profile, *, require_proxy=None, probe_relay=False):
        report = self.reports[profile.name]
        report = {**report, "reasons": list(report["reasons"])}
        if not probe_relay:
            report["auto_resolve_duplicate_ip"] = duplicate_ip.report(
                profile.name, active=report["desired_up"]
            )
        return report

    @staticmethod
    def call_admin(arguments, _stdin):
        capture = io.StringIO()
        with patch.object(sys, "argv", ["admin", *arguments]), contextlib.redirect_stdout(capture):
            code = admin.main()
        return json.loads(capture.getvalue()), code

    def run_cli(self, *arguments):
        capture = io.StringIO()
        with contextlib.redirect_stdout(capture):
            code = cli.main([*arguments, "--json"])
        output = json.loads(capture.getvalue())
        self.assertEqual(output["schema_version"], 1)
        return output, code

    def test_duplicate_resolution_cli_default_on_and_read_only_status(self):
        self.profile("extra", 1, "8.8.8.8")
        connections._wanted_file("extra").touch()
        action = ("auto-resolve-duplicate-ip", "extra")
        result, code = self.run_cli(*action)
        self.assertEqual(code, 0)
        self.assertTrue(result["auto_resolve_duplicate_ip"]["enabled"])
        self.assertEqual(result["auto_resolve_duplicate_ip"]["status"], "checking")
        self.assertFalse(config.LOCK_FILE.exists())
        self.assertEqual(self.run_cli(*action, "off")[1], 0)
        self.assertIs(config.read_json(config.STATE_DIR / "vpm-extra.duplicate-ip.json"), False)
        result, code = self.run_cli(*action, "on")
        self.assertNotEqual(code, 0)
        self.assertIn("may be interrupted", result["message"])
        self.assertFalse(duplicate_ip.enabled("extra"))
        result, code = self.run_cli(*action, "on", "--apply")
        self.assertEqual(code, 0)
        self.assertEqual(result["auto_resolve_duplicate_ip"]["status"], "online")
        with patch.object(duplicate_ip, "save", side_effect=AssertionError("Read mutated state")):
            result, code = self.run_cli("status")
            self.assertEqual(code, 0)
            self.assertTrue(result["profiles"][0]["auto_resolve_duplicate_ip"]["enabled"])
            self.assertEqual(self.run_cli("check", "--duplicates")[1], 0)
            self.assertEqual(self.run_cli(*action)[1], 0)
        self.assertEqual(self.run_cli(*action, "off")[1], 0)
        self.assertFalse(duplicate_ip.enabled("extra"))
        result, code = self.run_cli(*action)
        self.assertEqual(code, 0)
        self.assertEqual(result["auto_resolve_duplicate_ip"]["status"], "off")

    def test_duplicate_resolution_cli_rejects_main(self):
        self.profile("primary", 1, "8.8.8.8")
        main = SimpleNamespace(profile="primary")
        with patch.object(admin.main_vpn, "current", return_value=main):
            result, code = self.run_cli("auto-resolve-duplicate-ip", "primary", "on", "--apply")
        self.assertNotEqual(code, 0)
        self.assertIn("additional profiles", result["message"])
        self.assertFalse((config.STATE_DIR / "vpm-primary.duplicate-ip.json").exists())

    def test_list_uses_main_link_only_in_terminal_output(self):
        self.profile("primary", 1, "8.8.8.8")
        self.profile("extra", 2, None)
        main = SimpleNamespace(profile="primary", token="mock-token")
        with (
            patch.object(admin.main_vpn, "current", return_value=main) as current,
            patch.object(main_guard, "index") as index,
            patch.object(systemd, "service_state", return_value="inactive") as unit,
            patch.object(admin.main_vpn, "status") as status,
        ):
            payload, code = self.run_cli("list")
            self.assertEqual(code, 0)
            self.assertEqual(payload["profiles"], [p.public() for p in self.store.list()])
            current.assert_not_called()
            index.assert_not_called()
            unit.assert_not_called()
            for link, expected in ((7, "Active"), (None, "Offline")):
                with self.subTest(link=link), contextlib.redirect_stdout(io.StringIO()) as output:
                    index.reset_mock(return_value=True)
                    index.return_value = link
                    unit.reset_mock()
                    self.assertEqual(cli.main(["list", "--no-color"]), 0)
                    primary = next(
                        line for line in output.getvalue().splitlines() if "primary" in line
                    )
                    self.assertIn(expected, primary)
                    index.assert_called_once_with(main.token)
                    unit.assert_called_once_with("vpn-manager@extra.service")
            status.assert_not_called()

    @patch.object(probes, "host_public_ip", return_value="9.9.9.9")
    @patch.object(admin.main_vpn, "status")
    def test_no_host_probe_after_rollback(self, status, probe):
        self.profile("primary", 1, "8.8.8.8")
        status.side_effect = [
            {
                "profile": "primary",
                "connection": "verified",
                "protection": "active",
                "link_up": True,
                "public_ip": "8.8.8.8",
                "dns_check": "passed",
                "checked_at": "then",
            },
            None,
        ]
        result, code = self.run_cli("status", "--host-ip")
        probe.assert_not_called()
        self.assertEqual(code, 4)
        self.assertNotIn("main_vpn", result)

    @patch.object(admin.main_vpn, "status")
    def test_status_and_check_reject_main_report_after_rollback_during_scan(self, status):
        self.store.directory = self.runtime / "profiles"
        self.store.directory.mkdir()
        self.profile("primary", 1, "8.8.8.8")
        self.profile("other", 2, "9.9.9.9")
        main = {
            "profile": "primary",
            "connection": "verified",
            "protection": "active",
            "link_up": True,
            "public_ip": "8.8.8.8",
            "dns_check": "passed",
            "checked_at": "then",
        }

        def measure(profile):
            self.assertEqual(profile.name, "other")
            self.assertTrue(admin.recovery.restore_pending())
            return self.measure(profile)

        def restore_main(_token):
            status.return_value = None

        for arguments in (("status",), ("check", "--duplicates")):
            with (
                self.subTest(arguments=arguments),
                patch.object(admin.recovery.systemd, "arm_recovery_timer"),
                patch.object(admin.main_vpn, "restore", side_effect=restore_main) as restore,
                patch.object(health, "measure", side_effect=measure),
            ):
                status.return_value = main
                admin.recovery.start_main(lambda _: {})
                result, code = self.run_cli(*arguments)
                restore.assert_called_once()
                self.assertEqual(code, 4)
                self.assertNotIn("main_vpn", result)
                self.assertNotIn("profiles", result)

    def test_host_probe_holds_shared_recovery_lock(self):
        def probe():
            with self.assertRaises(admin.recovery.BusyError):
                admin.recovery.restore_pending()
            return "9.9.9.9"

        with patch.object(probes, "host_public_ip", side_effect=probe):
            self.assertEqual(self.run_cli("status", "--host-ip")[1], 0)

    def test_different_verified_ips_return_zero(self):
        self.profile("one", 1, "8.8.8.8")
        self.profile("two", 2, "9.9.9.9")
        output, code = self.run_cli("check", "--duplicates")
        self.assertEqual(code, 0)
        self.assertEqual(output["duplicate_check"]["state"], "verified")
        self.assertTrue(all(report["ready"] for report in output["profiles"]))

    def test_duplicate_ips_return_one_and_list_both_profiles(self):
        self.profile("one", 1, "8.8.8.8")
        self.profile("two", 2, "8.8.8.8")
        output, code = self.run_cli("check", "--duplicates")
        self.assertEqual(code, 1)
        self.assertEqual(output["duplicate_check"]["state"], "duplicate")
        self.assertEqual(output["duplicate_check"]["duplicate_profiles"], ["one", "two"])
        self.assertEqual(output["profiles"][0]["duplicates"], ["two"])
        self.assertFalse(output["profiles"][0]["ready"])

    def test_active_unverified_ip_returns_one(self):
        self.profile("one", 1, "8.8.8.8")
        self.profile("two", 2, None)
        output, code = self.run_cli("check", "--duplicates")
        self.assertEqual(code, 1)
        self.assertEqual(output["duplicate_check"]["unverified_profiles"], ["two"])
        self.assertEqual(output["duplicate_check"]["state"], "unverified")
        self.assertEqual(output["profiles"][0]["uniqueness"], "unknown")

    def test_intentionally_stopped_profile_does_not_block_active_profile(self):
        self.profile("one", 1, "8.8.8.8")
        self.profile("two", 2, None, desired=False, unit="inactive")
        output, code = self.run_cli("check", "--duplicates")
        self.assertEqual(code, 0)
        self.assertEqual(output["duplicate_check"]["active_profiles"], ["one"])
        self.assertEqual(output["profiles"][1]["uniqueness"], "not_applicable")
        ready, code = self.run_cli("ready", "one", "--unique")
        self.assertEqual(code, 0)
        self.assertTrue(ready["ready"])

    def test_check_with_no_active_profiles_reports_no_measurement(self):
        self.profile("one", 1, None, desired=False, unit="inactive")
        output, code = self.run_cli("check", "--duplicates")
        self.assertEqual(code, 0)
        self.assertEqual(output["duplicate_check"]["state"], "no_active_profiles")
        self.assertFalse(output["profiles"][0]["ready"])

    def test_status_stays_readable_and_ready_unique_still_fails(self):
        self.profile("one", 1, "8.8.8.8")
        self.profile("two", 2, None, unit="failed")
        output, code = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertTrue(output["profiles"][0]["ready"])
        ready, code = self.run_cli("ready", "one", "--unique")
        self.assertEqual(code, 1)
        self.assertEqual(ready["reasons"], ["unique_ip_unverified"])
        self.assertFalse(ready["ready"])

    def test_check_reports_duplicates_and_unverified_profiles_together(self):
        self.profile("one", 1, "8.8.8.8")
        self.profile("two", 2, "8.8.8.8")
        self.profile("three", 3, None)
        output, code = self.run_cli("check", "--duplicates")
        self.assertEqual(code, 1)
        self.assertEqual(output["duplicate_check"]["duplicate_profiles"], ["one", "two"])
        self.assertEqual(output["duplicate_check"]["unverified_profiles"], ["three"])

    @patch.object(probes, "host_public_ip")
    def test_default_status_keeps_mode_but_has_no_host_measurement(self, probe):
        self.profile("one", 1, "8.8.8.8")
        output, code = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertEqual(output["host_network"], "jaringan bawaan")
        self.assertEqual(output["host_network_status"], "unverified")
        self.assertEqual(
            output["host_ip_check"],
            {
                "state": "not_checked",
                "public_ip": None,
                "checked_at": None,
            },
        )
        probe.assert_not_called()

    @patch.object(probes, "host_public_ip", return_value="9.9.9.9")
    def test_explicit_host_check_measures_ip_without_claiming_route_verification(self, probe):
        output, code = self.run_cli("status", "--host-ip")
        self.assertEqual(code, 0)
        self.assertEqual(output["host_network_status"], "unverified")
        self.assertEqual(output["host_ip_check"]["state"], "verified")
        self.assertEqual(output["host_ip_check"]["public_ip"], "9.9.9.9")
        self.assertIsNotNone(output["host_ip_check"]["checked_at"])
        probe.assert_called_once_with()

    @patch.object(probes, "host_public_ip", return_value=None)
    def test_failed_requested_host_check_returns_one_with_no_ip(self, probe):
        self.profile("one", 1, "8.8.8.8")
        output, code = self.run_cli("status", "--host-ip")
        self.assertEqual(code, 1)
        self.assertEqual(output["host_network_status"], "unverified")
        self.assertEqual(output["host_ip_check"]["state"], "failed")
        self.assertIsNone(output["host_ip_check"]["public_ip"])
        self.assertTrue(output["profiles"][0]["ready"])
        probe.assert_called_once_with()

    @patch.object(probes, "host_public_ip")
    def test_duplicate_check_never_requests_host_ip(self, probe):
        self.profile("one", 1, "8.8.8.8")
        output, code = self.run_cli("check", "--duplicates")
        self.assertEqual(code, 0)
        self.assertEqual(output["host_ip_check"]["state"], "not_checked")
        probe.assert_not_called()

    @patch.object(admin.main_vpn, "status")
    @patch.object(probes, "_read")
    def test_main_host_check_uses_normal_route_and_requires_matching_ip(self, read, status):
        self.profile("primary", 1, "8.8.8.8")
        main = {
            "profile": "primary",
            "connection": "verified",
            "protection": "active",
            "link_up": True,
            "public_ip": "8.8.8.8",
            "dns_check": "passed",
            "checked_at": "then",
        }
        status.return_value = main
        for raw, expected, observed in (
            (b"8.8.8.8", "verified", "8.8.8.8"),
            (b"9.9.9.9", "mismatch", "9.9.9.9"),
            (None, "failed", None),
        ):
            with self.subTest(expected=expected):
                read.reset_mock()
                read.return_value = raw
                result, code = self.run_cli("status", "--host-ip")
                check = result["host_ip_check"]
                self.assertEqual(check["state"], expected)
                self.assertEqual(check["public_ip"], observed)
                self.assertNotEqual(check["checked_at"], "then")
                self.assertEqual(code, int(expected != "verified"))
                read.assert_called_once()
                command = read.call_args.args[0]
                self.assertEqual(command[0], "curl")
                self.assertNotIn("--interface", command)
                self.assertNotIn("--resolve", command)
        read.reset_mock()
        main.update(connection="unverified", public_ip=None)
        read.return_value = b"9.9.9.9"
        result, code = self.run_cli("status", "--host-ip")
        self.assertEqual(code, 1)
        self.assertEqual(result["host_ip_check"]["state"], "failed")
        self.assertEqual(result["host_ip_check"]["public_ip"], "9.9.9.9")
        read.reset_mock()
        main.update(protection="unverified")
        result, code = self.run_cli("status", "--host-ip")
        self.assertEqual(code, 1)
        self.assertEqual(result["host_ip_check"]["state"], "failed")
        self.assertFalse(result["profiles"][0]["ready"])
        read.assert_not_called()

    @patch.object(admin.main_vpn, "status")
    @patch.object(probes, "_read", return_value=b"9.9.9.9")
    def test_main_status_modes(self, read, status):
        from vpn_manager.menu_views import dashboard_rows

        self.profile("vpnmain", 1, None)
        for protection, connection, expected, label in (
            ("default", "down", "inactive", "Offline"),
            ("active", "down", "blocked", "Blocked"),
            ("active", "verified", "healthy", "Online"),
            ("active", "unverified", "unknown", "Unverified"),
            ("unverified", "down", "unknown", "Unverified"),
        ):
            with self.subTest(protection=protection, connection=connection):
                status.return_value = {
                    "profile": "vpnmain",
                    "protection": protection,
                    "connection": connection,
                    "link_up": connection != "down",
                    "desired_up": protection != "default",
                    "public_ip": "9.9.9.9" if connection == "verified" else None,
                    "kill_switch": "on",
                    "public_access": "automatic",
                    "dns_check": "unknown",
                    "checked_at": None,
                }
                result, code = self.run_cli("status", "--host-ip")
                row = result["profiles"][0]
                self.assertEqual(row["state"], expected)
                self.assertEqual(code, int(expected in ("blocked", "unknown")))
                self.assertIn(label, dashboard_rows(result, 100)[1][0][1])
                capture = io.StringIO()
                with contextlib.redirect_stdout(capture):
                    self.assertEqual(cli.main(["status", "--host-ip", "--no-color"]), code)
                output = capture.getvalue()
                self.assertGreaterEqual(output.count(label), 2)
                if expected == "inactive":
                    self.assertEqual(row["reasons"], [])
                    self.assertNotIn("Blocked", output)
                    for line in (
                        "Host  Default network  ·  IPv4  9.9.9.9",
                        "vpnmain  Offline  ·  Default network",
                        "Kill Switch  On",
                        "Public Access  Automatic",
                    ):
                        self.assertIn(line, output)
