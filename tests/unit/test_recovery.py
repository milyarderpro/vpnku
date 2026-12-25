import contextlib
import io
import json
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from vpn_manager import admin, cli, config, worker
from vpn_manager.errors import PermissionError, VpnError
from vpn_manager.linux import systemd
from vpn_manager.services import recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.marker = self.state / "recovery-test.marker"
        self.journal = self.state / "recovery.json"
        self.boot_id = self.state / "boot-id"
        self.boot_id.write_text(str(uuid.uuid4()), encoding="ascii")
        self.enterContext(patch.object(config, "STATE_DIR", self.state))
        self.enterContext(patch.object(recovery, "BOOT_ID_FILE", self.boot_id))
        self.owner = self.enterContext(patch.object(admin, "check_owner"))
        self.enterContext(patch.object(cli, "_call_admin", side_effect=self.call_admin))
        self.scheduled = set()
        self.expected_before = False
        self.systemctl = self.enterContext(
            patch.object(systemd, "run", side_effect=self.run_systemd)
        )

    def run_systemd(self, args):
        action, unit = args[1], args[-1]
        if action == "start":
            self.assertEqual(self.marker.exists(), self.expected_before)
            self.assertTrue(self.journal.exists())
            self.scheduled.add(unit)
        elif action == "stop":
            self.scheduled.discard(unit)
        elif action == "show":
            state = b"waiting\n" if unit in self.scheduled else b"dead\n"
            return CompletedProcess(args, 0, state, b"")
        return CompletedProcess(args, 0, b"", b"")

    @staticmethod
    def call_admin(arguments, _data):
        output = io.StringIO()
        with patch.object(sys, "argv", ["admin", *arguments]), contextlib.redirect_stdout(output):
            code = admin.main()
        return json.loads(output.getvalue()), code

    def run_cli(self, *arguments, code=0):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(cli.main([*arguments, "--json"]), code)
        result = json.loads(output.getvalue())
        self.assertEqual(result["schema_version"], 1)
        return result

    def start(self):
        self.expected_before = self.marker.exists()
        result = self.run_cli("recovery", "test")
        self.assertEqual(result["transaction_state"], "pending")
        self.assertEqual(result["timeout_seconds"], 180)
        return result["transaction_id"]

    def run_worker(self, *arguments):
        with (
            patch.object(sys, "argv", ["worker", *arguments]),
            patch.object(worker.os, "geteuid", return_value=0),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return worker.main()

    def test_preview_only_lists_the_app_owned_change(self):
        result = self.run_cli("recovery", "test", "--dry-run")
        self.assertEqual(result["transaction_state"], "preview")
        self.assertEqual(result["changes"], {"test_marker": {"before": False, "after": True}})
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.journal.exists())
        self.systemctl.assert_not_called()

    def test_confirmation_survives_a_late_timer(self):
        transaction_id = self.start()
        self.assertTrue(self.marker.exists())
        self.run_cli("confirm", transaction_id)
        self.assertEqual(self.run_worker("recover-timer", transaction_id), 0)
        self.assertTrue(self.marker.exists())
        self.assertFalse(self.journal.exists())
        self.run_cli("confirm", transaction_id, code=2)

    def test_timer_recovers_after_the_cli_exits_and_refuses_late_confirm(self):
        transaction_id = self.start()
        deadline = config.read_json(self.journal)["deadline_ns"]
        with patch.object(recovery.time, "monotonic_ns", return_value=deadline):
            self.run_cli("confirm", transaction_id, code=2)
        self.assertEqual(self.run_worker("recover-timer", transaction_id), 0)
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.journal.exists())
        self.run_cli("confirm", transaction_id, code=2)

    def test_previous_timer_cannot_undo_a_new_transaction(self):
        old_id = self.start()
        self.run_cli("rollback", old_id)
        new_id = self.start()
        self.run_cli("rollback", old_id, code=2)
        self.assertEqual(self.run_worker("recover-timer", old_id), 0)
        self.assertTrue(self.marker.exists())
        self.run_cli("rollback", new_id)
        self.assertFalse(self.marker.exists())

    def test_reject_wrong_id_and_second_transaction(self):
        transaction_id = self.start()
        self.run_cli("confirm", "bad/id", code=2)
        self.run_cli("rollback", uuid.uuid4().hex, code=2)
        self.run_cli("recovery", "test", code=4)
        self.assertEqual(config.read_json(self.journal)["transaction_id"], transaction_id)

    def test_reject_timer_that_never_reaches_waiting(self):
        self.systemctl.side_effect = None
        self.systemctl.return_value = CompletedProcess([], 0, b"dead\n", b"")
        self.run_cli("recovery", "test", code=1)
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.journal.exists())

    def test_reject_timer_start_error(self):
        def fail_start(args):
            if args[1] == "start":
                raise VpnError("Failed systemctl call")
            return self.run_systemd(args)

        self.systemctl.side_effect = fail_start
        self.run_cli("recovery", "test", code=1)
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.journal.exists())

    def test_boot_restores_a_preexisting_marker_and_rejects_old_confirmation(self):
        first_id = self.start()
        self.run_cli("confirm", first_id)
        second_id = self.start()
        self.assertFalse(self.marker.exists())
        self.boot_id.write_text(str(uuid.uuid4()), encoding="ascii")
        self.systemctl.reset_mock()
        self.run_cli("confirm", second_id, code=2)
        self.assertEqual(self.run_worker("recover-boot"), 0)
        self.assertEqual(self.run_worker("recover-boot"), 0)
        self.assertTrue(self.marker.exists())
        self.assertFalse(self.journal.exists())
        self.systemctl.assert_not_called()

    def test_emergency_works_without_systemd(self):
        self.start()
        self.systemctl.reset_mock()
        self.systemctl.side_effect = VpnError("No systemd")
        result = self.run_cli("recovery", "emergency")
        self.assertEqual(result["transaction_state"], "rolled_back")
        self.assertIn("original public IP", result["warning"])
        self.assertEqual(self.run_cli("recovery", "emergency")["transaction_state"], "idle")
        self.assertFalse(self.marker.exists())
        self.systemctl.assert_not_called()

    def test_restore_failure_retains_snapshot_for_retry(self):
        transaction_id = self.start()
        with patch.object(recovery, "_set_marker", side_effect=OSError):
            self.assertEqual(self.run_worker("recover-timer", transaction_id), 1)
        self.assertTrue(self.journal.exists())
        self.assertEqual(self.run_worker("recover-timer", transaction_id), 0)
        self.assertFalse(self.journal.exists())
        self.assertFalse(self.marker.exists())

    def test_lock_prevents_timer_and_owner_from_finishing_together(self):
        transaction_id = self.start()
        with config.change_lock(self.state / "recovery.lock"):
            self.assertEqual(self.run_worker("recover-timer", transaction_id), 1)
            self.run_cli("confirm", transaction_id, code=4)
        self.assertEqual(self.run_worker("recover-timer", transaction_id), 0)
        self.assertFalse(self.marker.exists())

    def test_corrupt_snapshot_fails_without_removing_files(self):
        self.marker.touch()
        corrupt = '{"changes": {"other_file": {"before": false}}}'
        self.journal.write_text(corrupt, encoding="ascii")
        self.assertEqual(self.run_worker("recover-boot"), 1)
        self.assertEqual(self.journal.read_text(encoding="ascii"), corrupt)
        self.assertTrue(self.marker.exists())

    def test_recovery_checks_owner_before_any_system_action(self):
        self.owner.side_effect = PermissionError("Denied")
        self.run_cli("recovery", "test", code=3)
        self.run_cli("recovery", "emergency", code=3)
        self.systemctl.assert_not_called()
        self.assertFalse(self.journal.exists())
