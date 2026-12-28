import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from vpn_manager import admin, config
from vpn_manager.errors import BusyError, InputError


class ProfileWaitTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "changes.lock"
        self.enterContext(patch.multiple(config, RUNTIME_DIR=root, LOCK_FILE=self.path))
        self.read = self.enterContext(patch.object(admin, "_read_action", return_value=({}, 0)))
        self.change = self.enterContext(patch.object(admin, "_change", return_value={}))

    def request(self, action):
        options = admin._menu_arguments(["menu-data", "profile", action, "vpn05"])
        return admin._profile_action(action, options)

    def test_open_and_connect_wait_for_conflicting_lock_before_dispatch(self):
        for action in ("info", "up"):
            with self.subTest(action=action), ExitStack() as holder:
                holder.enter_context(config.change_lock(self.path, shared=action == "up"))

                def release(delay, action=action):
                    handler = self.read if action == "info" else self.change
                    handler.assert_not_called()
                    holder.close()

                with patch("time.sleep", side_effect=release) as sleep:
                    self.assertEqual(self.request(action), ({}, 0))
                    sleep.assert_called_once()
        self.change.assert_called_once()
        self.read.assert_called_once()

    def test_report_waits_for_writer_and_rejects_mutations(self):
        with ExitStack() as holder:
            holder.enter_context(config.change_lock(self.path))
            options = admin._menu_arguments(["menu-data", "report", "status"])
            with patch("time.sleep", side_effect=lambda delay: holder.close()):
                self.assertEqual(admin._profile_action("status", options), ({}, 0))
        self.read.assert_called_once()
        for args in (["up", "vpn05"], ["proxy", "stop", "vpn05"]):
            with self.assertRaises(InputError):
                admin._menu_arguments(["menu-data", "report", *args])

    def test_timeout_never_starts_connect(self):
        with (
            config.change_lock(self.path, shared=True),
            patch("time.monotonic", side_effect=[0, 0, 3]),
            patch("time.sleep"),
            self.assertRaisesRegex(BusyError, "Request not started"),
        ):
            self.request("up")
        self.change.assert_not_called()

    def test_busy_inside_connect_is_never_retried(self):
        self.change.side_effect = BusyError("Private key is already active on vpn02.")
        with patch("time.sleep") as sleep, self.assertRaisesRegex(BusyError, "vpn02"):
            self.request("up")
        self.change.assert_called_once()
        sleep.assert_not_called()

    def test_disconnect_keeps_immediate_busy(self):
        with config.change_lock(self.path), patch("time.sleep") as sleep:
            with self.assertRaises(BusyError):
                self.request("down")
            sleep.assert_not_called()
        self.change.assert_not_called()

    def test_cli_connect_waits_for_the_other_connection(self):
        with ExitStack() as holder:
            holder.enter_context(config.change_lock(self.path))
            with patch("time.sleep", side_effect=lambda delay: holder.close()):
                options = admin.parse_arguments(["up", "vpn05"])
                self.assertEqual(admin._profile_action("up", options), ({}, 0))
        self.change.assert_called_once()
