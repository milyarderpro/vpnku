import tempfile
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager import config
from vpn_manager.errors import BusyError
from vpn_manager.errors import ReconnectIssue as Issue
from vpn_manager.services import automatic, connections, duplicate_ip, health, main_vpn, schedule
from vpn_manager.services.profiles import ProfileStore


class DuplicateIPTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(root)
        self.enterContext(
            patch.multiple(
                config, STATE_DIR=root, RUNTIME_DIR=root, LOCK_FILE=root / "changes.lock"
            )
        )
        self.enterContext(patch.object(automatic, "ProfileStore", return_value=self.store))
        self.enterContext(patch.object(automatic.systemd, "change_services"))
        self.enterContext(patch.object(automatic.systemd, "configure_timer"))
        self.clock = self.enterContext(patch.object(automatic, "monotonic", return_value=100))
        self.online = automatic.Observation(address="93.184.215.14")
        self.observe = self.enterContext(
            patch.object(automatic, "_observe_profile", return_value=self.online)
        )
        self.restart = self.enterContext(
            patch.object(automatic, "_reconnect", side_effect=self.reconnect)
        )
        self.enterContext(
            patch.object(automatic, "_verify_profile_ip", return_value=("8.8.8.8", None))
        )
        self.measure = self.enterContext(patch.object(health, "measure", side_effect=self.probe))
        self.addresses = {}
        self.changed_addresses = {}

    def profile(self, name, key, started, address="8.8.8.8", *, connected=True):
        profile = self.store.add(name, wireguard_fixture(key), "Lab location", None)
        self.addresses[name] = address
        if connected:
            automatic.begin(profile, "profile")
            self.record_start(name, started)
            connections._wanted_file(name).touch()
            automatic.record_connection(name)
        return profile

    @staticmethod
    def record_start(name, started):
        if started is not None:
            with patch.object(duplicate_ip, "monotonic_ns", return_value=started):
                duplicate_ip.record_start(name)

    def probe(self, profile, *, require_proxy):
        connected = connections.requested(profile.name)
        return {
            "profile": profile.name,
            "desired_up": connected,
            "tunnel_unit": "active" if connected else "inactive",
            "tunnel_link": "up" if connected else "down",
            "public_ip": self.addresses[profile.name] if connected else None,
        }

    def reconnect(self, profile, issue, *, rotate_endpoint):
        if issue != Issue.PROXY:
            self.record_start(profile.name, 1000 + self.restart.call_count)
            connections._wanted_file(profile.name).touch()
        if profile.name in self.changed_addresses:
            self.addresses[profile.name] = self.changed_addresses[profile.name].pop(0)
        return self.online

    def test_opt_in_rechecks_then_restarts_younger_and_stops_when_unique(self):
        self.profile("older", 1, 10)
        target = self.profile("target", 2, 20)
        automatic.tick(target.name)
        self.measure.assert_not_called()
        self.restart.assert_not_called()
        self.changed_addresses[target.name] = ["1.1.1.1"]
        automatic.configure_duplicate_ip(target.name, True)
        automatic.tick(target.name)
        self.restart.assert_called_once_with(target, Issue.LINK, rotate_endpoint=False)
        self.assertEqual(self.measure.call_count, 4)
        self.assertEqual(
            duplicate_ip.state(target.name), duplicate_ip.Resolution(attempts=1, status="unique")
        )
        automatic.tick(target.name)
        self.assertEqual(self.measure.call_count, 4)

    def test_three_profiles_preserve_main_and_oldest_and_keep_limit_across_conflicts(self):
        self.profile("oldest", 1, 10)
        target = self.profile("target", 2, 20)
        self.profile("primary", 3, 30, connected=False)
        self.record_start("primary", 30)
        primary = {
            "profile": "primary",
            "desired_up": True,
            "link_up": True,
            "connection": "verified",
            "protection": "active",
            "public_ip": "1.1.1.1",
        }
        self.enterContext(
            patch.object(main_vpn, "current", return_value=SimpleNamespace(profile="primary"))
        )
        self.enterContext(patch.object(main_vpn, "status", return_value=primary))
        automatic.configure_duplicate_ip("oldest", True)
        automatic.configure_duplicate_ip("target", True)
        self.changed_addresses["target"] = ["1.1.1.1", "8.8.8.8", "1.1.1.1"]
        for _ in range(5):
            automatic.tick("oldest")
            automatic.tick("target")
        self.assertEqual([call.args[0] for call in self.restart.call_args_list], [target] * 3)
        self.assertEqual(
            duplicate_ip.state("target"),
            duplicate_ip.Resolution(attempts=3, status="duplicate", duplicates=("primary",)),
        )
        self.assertEqual(self.measure.call_count, 20)

    def test_same_time_keeps_alphabetically_first_and_unknown_order_defers(self):
        self.profile("alpha", 1, 10)
        self.profile("beta", 2, 10)
        self.profile("third", 3, None)
        automatic.configure_duplicate_ip("alpha", True)
        automatic.configure_duplicate_ip("beta", True)
        automatic.tick("beta")
        self.assertEqual(duplicate_ip.state("beta").status, "unverified")
        self.restart.assert_not_called()
        self.addresses["third"] = "1.1.1.1"
        automatic.record_connection("third")
        automatic.tick("alpha")
        automatic.tick("beta")
        self.assertEqual(self.restart.call_args.args[0].name, "beta")
        self.assertEqual(self.restart.call_count, 1)

    def test_unknown_ip_never_reports_unique_and_waits_for_a_connection_event(self):
        self.profile("older", 1, 10, None)
        self.profile("target", 2, 20)
        automatic.configure_duplicate_ip("target", True)
        automatic.tick("target")
        automatic.tick("target")
        self.assertEqual(duplicate_ip.state("target").status, "unverified")
        self.assertEqual(self.measure.call_count, 2)
        self.addresses["older"] = "1.1.1.1"
        automatic.record_connection("older")
        automatic.tick("target")
        self.assertEqual(duplicate_ip.state("target").status, "unique")
        self.restart.assert_not_called()

    def test_budget_reopens_after_verified_resolution_or_independent_connection(self):
        self.profile("older", 1, 10)
        self.profile("target", 2, 20)
        automatic.configure_duplicate_ip("target", True)
        for _ in range(3):
            automatic.tick("target")
        automatic.configure_duplicate_ip("target", False)
        automatic.configure_duplicate_ip("target", True)
        automatic.tick("target")
        self.assertEqual(self.restart.call_count, 3)
        self.addresses["older"] = "1.1.1.1"
        automatic.record_connection("older")
        automatic.tick("target")
        self.assertEqual(duplicate_ip.state("target").status, "unique")
        self.addresses["older"] = "8.8.8.8"
        automatic.record_connection("older")
        automatic.tick("target")
        self.assertEqual(duplicate_ip.state("target").attempts, 1)
        automatic.record_connection("target", independent=True)
        automatic.tick("target")
        self.assertEqual(duplicate_ip.state("target").attempts, 1)
        self.assertEqual(self.restart.call_count, 5)

    def test_due_schedule_is_rechecked_after_slow_ip_probes(self):
        self.profile("older", 1, 10)
        target = self.profile("target", 2, 20)
        automatic.configure_schedule("target", "1m")
        automatic.configure_duplicate_ip("target", True)
        self.clock.return_value = 159

        def slow_probe(profile, *, require_proxy):
            self.clock.return_value = 160
            return self.probe(profile, require_proxy=require_proxy)

        self.measure.side_effect = slow_probe
        automatic.tick("target")
        self.restart.assert_not_called()
        automatic.tick("target")
        self.restart.assert_called_once_with(target, Issue.LINK, rotate_endpoint=False)
        self.assertEqual(duplicate_ip.state("target").attempts, 0)

    def test_scheduled_restart_and_failed_conflict_restart_use_existing_recovery(self):
        self.profile("older", 1, 10)
        target = self.profile("target", 2, 20)
        automatic.configure_schedule("target", "1m")
        automatic.configure_duplicate_ip("target", True)
        self.clock.return_value = 160
        automatic.tick("target")
        self.restart.assert_called_once_with(target, Issue.LINK, rotate_endpoint=False)
        self.measure.assert_not_called()
        self.assertEqual(duplicate_ip.state("target").attempts, 0)
        self.restart.side_effect = [automatic.Observation(Issue.LINK), self.online]
        automatic.tick("target")
        retry = automatic._state("target")
        self.assertEqual(retry.reason, Issue.LINK)
        self.assertEqual(duplicate_ip.state("target").attempts, 1)
        self.observe.return_value = automatic.Observation(Issue.LINK)
        automatic.tick("target")
        self.assertEqual(self.restart.call_count, 2)
        self.clock.return_value = retry.due
        automatic.tick("target")
        self.assertEqual(self.restart.call_count, 3)
        self.restart.assert_called_with(target, Issue.LINK, rotate_endpoint=True)
        self.assertEqual(duplicate_ip.state("target").attempts, 1)
        self.assertEqual(schedule.interval("target"), 60)

    def test_busy_and_off_or_disconnect_cancel_or_defer_work(self):
        self.profile("older", 1, 10)
        self.profile("target", 2, 20)
        automatic.configure_duplicate_ip("target", True)
        self.restart.side_effect = BusyError("Service changing")
        with self.assertRaises(BusyError):
            automatic.tick("target")
        self.assertEqual(duplicate_ip.state("target").attempts, 0)
        update = automatic._needs_update

        def cancel_after_read(name, cancel):
            needed = update(name)
            cancel()
            return needed

        for cancel in (
            partial(automatic.configure_duplicate_ip, "target", False),
            partial(automatic.pause, "target"),
        ):
            with patch.object(
                automatic, "_needs_update", side_effect=partial(cancel_after_read, cancel=cancel)
            ):
                automatic.tick("target")
            self.restart.assert_called_once()
            automatic.configure_duplicate_ip("target", True)

    def test_autostart_checks_after_connect_and_proxy_repair_keeps_connection_order(self):
        self.profile("older", 1, 10)
        target = self.profile("target", 2, None, connected=False)
        automatic.configure_duplicate_ip("target", True)
        automatic.configure(target, "on", "profile")
        automatic.tick("target")
        self.assertTrue(duplicate_ip.state("target").pending)
        self.restart.assert_called_once_with(target, Issue.TUNNEL, rotate_endpoint=False)
        connected = duplicate_ip.started_at("target")
        self.observe.return_value = automatic.Observation(Issue.PROXY)
        automatic.tick("target")
        self.clock.return_value = automatic._state("target").due
        automatic.tick("target")
        self.restart.assert_called_with(target, Issue.PROXY, rotate_endpoint=True)
        self.assertEqual(duplicate_ip.started_at("target"), connected)
        self.observe.return_value = self.online
        automatic.tick("target")
        self.assertEqual(duplicate_ip.state("target").attempts, 1)

    def test_timer_checks_when_a_manual_connection_finishes_after_initial_dns_failure(self):
        self.profile("older", 1, 10)
        target = self.profile("target", 2, 20, connected=False)
        automatic.configure_duplicate_ip("target", True)
        automatic.begin(target, "profile")
        self.record_start("target", 20)
        connections._wanted_file("target").touch()
        self.assertFalse(duplicate_ip.state("target").pending)
        automatic.tick("target")
        self.assertTrue(duplicate_ip.state("target").pending)
        self.restart.assert_not_called()
        automatic.tick("target")
        self.restart.assert_called_once_with(target, Issue.LINK, rotate_endpoint=False)


if __name__ == "__main__":
    unittest.main()
