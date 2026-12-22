import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vpn_manager import admin, cli, config
from vpn_manager.errors import BusyError, PermissionError, VpnError
from vpn_manager.linux.commands import run


class FoundationTests(unittest.TestCase):
    def test_configuration_is_private_and_lock_rejects_second_writer(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            config.write_json(path, {"owner_uid": 1000})
            self.assertEqual(config.read_json(path), {"owner_uid": 1000})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with config.change_lock(path):
                with self.assertRaises(BusyError):
                    with config.change_lock(path):
                        self.fail("a second writer took the lock")

    @patch("vpn_manager.admin.config.owner_uid", return_value=1000)
    @patch("vpn_manager.admin.os.geteuid", return_value=0)
    def test_admin_checks_identity(self, _geteuid, _owner):
        with patch.dict("os.environ", {"SUDO_UID": "1000"}):
            admin.check_owner()
        with patch.dict("os.environ", {"SUDO_UID": "1001"}):
            with self.assertRaises(PermissionError):
                admin.check_owner()

    def test_command_treats_special_characters_as_literal_and_hides_stderr(self):
        argument = "$(printf secret); test"
        self.assertEqual(run(["printf", "%s", argument]).stdout.decode(), argument)
        with self.assertRaises(VpnError) as error:
            run(["sh", "-c", "echo secret >&2; exit 1"])
        self.assertNotIn("secret", str(error.exception))

    @patch("vpn_manager.cli.diagnose", return_value={"missing_packages": ["wireguard-tools"]})
    def test_doctor_and_invalid_command_return_one_json_object(self, _diagnose):
        for arguments, code in [(["doctor", "--json"], 1), (["--json", "unknown"], 2)]:
            with self.subTest(arguments=arguments):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(cli.main(arguments), code)
                self.assertEqual(json.loads(output.getvalue())["schema_version"], 1)
