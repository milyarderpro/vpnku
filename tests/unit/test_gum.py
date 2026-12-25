import contextlib
import io
import json
import subprocess
import unittest
from unittest.mock import patch

from vpn_manager import cli
from vpn_manager.linux import gum


class GumTests(unittest.TestCase):
    def test_versions_and_probe_failures(self):
        for output, code, status, version in [
            ("gum version v0.17.0 (6045525)\n", 0, "ready", "0.17.0"),
            ("gum version 1.0.0\n", 0, "ready", "1.0.0"),
            ("gum version v0.16.9\n", 0, "outdated", "0.16.9"),
            ("gum version v0.17.0-rc.1\n", 0, "failed", None),
            ("gum version", 0, "failed", None),
            ("gum version v0.17.0\n", 1, "failed", None),
        ]:
            with (
                self.subTest(output=output, code=code),
                patch.object(
                    gum, "run_terminal", return_value=subprocess.CompletedProcess([], code, output)
                ) as run,
            ):
                result = gum.check_gum("/test/gum")
                self.assertEqual((result.status, result.version), (status, version))
                self.assertEqual(result.path, "/test/gum" if status == "ready" else None)
                self.assertEqual(run.call_args.args, ("/test/gum", ["--version"]))
                self.assertEqual(run.call_args.kwargs["timeout_seconds"], 5)
                self.assertTrue(run.call_args.kwargs["quiet"])
        with patch.object(gum, "run_terminal", side_effect=subprocess.TimeoutExpired("gum", 5)):
            self.assertEqual(gum.check_gum("/test/gum").status, "failed")

    def test_private_fallback_and_preference_for_compatible_external(self):
        external = "/test/gum"
        private = "/test/private/gum"
        with (
            patch.object(gum.os, "geteuid", return_value=1000),
            patch.object(gum.shutil, "which", return_value=external),
            patch.object(gum.os.path, "lexists", return_value=True),
            patch.object(gum, "check_gum", return_value=gum.GumCheck("ready", external)) as check,
        ):
            self.assertEqual(gum.find_gum(private).path, external)
            check.assert_called_once_with(external)
            check.reset_mock()
            check.side_effect = [gum.GumCheck("outdated"), gum.GumCheck("ready", private)]
            self.assertEqual(gum.find_gum(private).path, private)
            self.assertEqual([call.args[0] for call in check.call_args_list], [external, private])

    def test_root_doctor_does_not_execute_gum(self):
        with (
            patch.object(gum.os, "geteuid", return_value=0),
            patch.object(gum, "check_gum") as check,
        ):
            result = gum.find_gum()
            self.assertEqual(result.status, "failed")
            self.assertIn("without sudo", result.hint)
            check.assert_not_called()

    def test_doctor_reports_missing_gum_without_requiring_it(self):
        with (
            patch("vpn_manager.services.doctor.executable", return_value="/test/program"),
            patch("vpn_manager.services.doctor.read_lines", return_value=None),
            patch("vpn_manager.services.doctor.dns_state", return_value="unknown"),
            patch.object(gum.os, "geteuid", return_value=1000),
            patch.object(gum.shutil, "which", return_value=None),
            patch.object(gum.os.path, "lexists", return_value=False),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(cli.main(["doctor", "--json"]), 0)
            report = json.loads(output.getvalue())
            self.assertEqual(report["schema_version"], 1)
            self.assertEqual(report["missing_packages"], [])
            self.assertEqual(report["gum"]["status"], "missing")
            self.assertIn("Install Gum 0.17+", report["gum"]["hint"])
