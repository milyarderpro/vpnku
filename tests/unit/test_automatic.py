import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager import config
from vpn_manager.errors import BusyError, VpnError
from vpn_manager.services import automatic, main_vpn
from vpn_manager.services.profiles import ProfileStore


class AutomaticTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(root)
        self.profile = self.store.add("office", wireguard_fixture(), "", "1080")
        self.enterContext(
            patch.multiple(
                config,
                STATE_DIR=root,
                RUNTIME_DIR=root,
                LOCK_FILE=root / "changes.lock",
            )
        )
        self.clock = self.enterContext(patch.object(automatic.time, "monotonic", return_value=100))
        self.units = self.enterContext(patch.object(automatic.systemd, "change_services"))
        self.enterContext(patch.object(automatic.systemd, "timer_enabled", return_value=True))
        self.enable = self.enterContext(patch.object(automatic.systemd, "configure_timer"))
        self.enterContext(patch.object(automatic, "ProfileStore", return_value=self.store))
        self.healthy = self.enterContext(patch.object(automatic, "_healthy", return_value=False))
        self.reconnect = self.enterContext(patch.object(automatic, "_reconnect"))

    def test_boot_opt_in_with_proxy_then_manual_down(self):
        automatic.tick("office")
        self.reconnect.assert_not_called()
        automatic.configure(self.profile, "on", "profile")
        self.enable.assert_called_once_with("enable", "vpn-manager-auto@office.timer")
        self.units.assert_not_called()
        automatic.tick("office")
        self.reconnect.assert_called_once_with(self.profile)
        self.assertTrue(automatic.proxy.requested("office"))
        automatic.pause("office")
        self.clock.return_value += 200
        automatic.tick("office")
        self.reconnect.assert_called_once()
        self.assertEqual(automatic.configure(self.profile, "status", "")["autostart"], "profile")

    def test_exponential_retry_is_bounded_and_resets_on_health(self):
        automatic.begin(self.profile, "profile")
        self.reconnect.side_effect = VpnError("failed")
        automatic.tick("office")
        for index, delay in enumerate(automatic.DELAYS, 1):
            self.clock.return_value += delay - 1
            automatic.tick("office")
            self.assertEqual(self.reconnect.call_count, index - 1)
            self.clock.return_value += 1
            with self.assertRaises(VpnError):
                automatic.tick("office")
        self.clock.return_value += 1000
        automatic.tick("office")
        self.assertEqual(automatic.configure(self.profile, "status", "")["reconnect"], "exhausted")
        self.healthy.return_value = True
        automatic.tick("office")
        self.assertEqual(automatic.configure(self.profile, "status", "")["reconnect"], "monitoring")

    def test_proxy_request_survives_failed_explicit_connect(self):
        from vpn_manager.services import connections

        self.units.side_effect = VpnError("start failed")
        with (
            patch.object(automatic.systemd, "service_state", return_value="inactive"),
            self.assertRaisesRegex(VpnError, "start failed"),
        ):
            connections.start(self.profile, retain_proxy_request=True)
        self.assertTrue(automatic.proxy.requested("office"))

    def test_main_boot_intent_never_starts_the_isolated_profile(self):
        automatic.configure(self.profile, "on", "main")
        automatic.tick("office")
        self.reconnect.assert_not_called()
        self.assertFalse(automatic.proxy.requested("office"))

    def test_healthy_monitor_shares_readers_but_blocks_writers(self):
        automatic.begin(self.profile, "profile")

        def healthy(profile):
            with (
                config.change_lock(config.LOCK_FILE, shared=True),
                self.assertRaises(BusyError),
                config.change_lock(config.LOCK_FILE),
            ):
                self.fail("Writer entered during observation")
            return True

        self.healthy.side_effect = healthy
        automatic.tick("office")
        self.healthy.assert_called_once()
        self.reconnect.assert_not_called()

    def test_unhealthy_monitor_cannot_write_under_reader_and_rechecks_health(self):
        automatic.begin(self.profile, "profile")
        with config.change_lock(config.LOCK_FILE, shared=True), self.assertRaises(BusyError):
            automatic.tick("office")
        self.assertEqual(automatic._state("office"), automatic.Retry("profile"))
        self.healthy.side_effect = [False, True]
        automatic.tick("office")
        self.assertEqual(automatic._state("office"), automatic.Retry("profile"))
        self.reconnect.assert_not_called()

    def test_main_monitor_shares_observation_and_respects_pending_recovery(self):
        automatic.begin(self.profile, "main")
        with (
            patch.object(main_vpn, "current", return_value=SimpleNamespace(profile="office")),
            patch.object(main_vpn, "automatic_health", return_value=(True, True)) as probe,
            config.change_lock(config.LOCK_FILE, shared=True),
            automatic.recovery.observation(),
        ):
            automatic.tick("office")
            probe.assert_called_once()
            automatic.recovery._journal().touch()
            with self.assertRaises(BusyError):
                automatic.tick("office")
            probe.assert_called_once()

    def test_slow_probe_does_not_block_other_monitors_or_readers(self):
        started, release = Event(), Event()

        def probe(profile):
            if profile.name == "p0":
                started.set()
                self.assertTrue(release.wait(5))
            return True

        self.healthy.side_effect = probe
        with (
            patch.object(automatic, "_state", return_value=automatic.Retry("profile")),
            patch.object(
                self.store,
                "get",
                side_effect=lambda name: SimpleNamespace(
                    name=name,
                    replacement_pending=False,
                ),
            ),
            ThreadPoolExecutor(max_workers=8) as pool,
        ):
            for count in (10, 50):
                started.clear()
                release.clear()
                slow = pool.submit(automatic.tick, "p0")
                try:
                    self.assertTrue(started.wait(2))
                    for _ in range(100):
                        with config.change_lock(config.LOCK_FILE, shared=True):
                            pass
                    list(pool.map(automatic.tick, [f"p{i}" for i in range(1, count)]))
                finally:
                    release.set()
                slow.result()
        self.assertEqual(self.healthy.call_count, 60)
        self.reconnect.assert_not_called()

    def test_overlapping_operation_does_not_consume_attempt(self):
        automatic.begin(self.profile, "profile")
        with config.change_lock(config.LOCK_FILE), self.assertRaises(BusyError):
            automatic.tick("office")
        self.healthy.assert_not_called()
        self.assertEqual(automatic._state("office"), automatic.Retry("profile"))

    def test_main_retry_failure_restores_closed_policy_using_saved_endpoint(self):
        token = "a" * 32
        guard = main_vpn.main_guard.Guard(("eth0",), (), True, False)
        state = main_vpn.MainVPN("office", token, "192.0.2.1", guard)
        with (
            patch.object(automatic.systemd, "require_main_boot_guard"),
            patch.object(
                main_vpn.main_network, "nftables_service_state", return_value="compatible"
            ),
            patch.object(main_vpn.connections, "check_key_available"),
            patch.object(main_vpn.main_guard, "disconnect") as disconnect,
            patch.object(main_vpn, "_use_profile", side_effect=VpnError("offline")) as connect,
            patch.object(main_vpn.main_guard, "release") as release,
            self.assertRaises(VpnError),
        ):
            main_vpn.reconnect(state, self.profile)
        self.assertEqual(disconnect.call_count, 2)
        connect.assert_called_once_with(state, self.profile)
        release.assert_not_called()
