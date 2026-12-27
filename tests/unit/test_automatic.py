import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from subprocess import CompletedProcess
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, ServiceStopError, VpnError
from vpn_manager.errors import ReconnectIssue as Issue
from vpn_manager.services import automatic, connections, duplicate_ip, main_vpn, proxy, schedule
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
        duplicate_ip.save_setting(self.profile.name, False)
        self.clock = self.enterContext(patch.object(automatic, "monotonic", return_value=100))
        self.units = self.enterContext(patch.object(automatic.systemd, "change_services"))
        self.enterContext(patch.object(automatic.systemd, "timer_enabled", return_value=True))
        self.enable = self.enterContext(patch.object(automatic.systemd, "configure_timer"))
        self.enterContext(patch.object(automatic, "ProfileStore", return_value=self.store))
        self.offline = automatic.Observation(Issue.LINK)
        self.online = automatic.Observation(address="93.184.215.14")
        self.observe = self.enterContext(
            patch.object(automatic, "_observe_profile", return_value=self.offline)
        )
        self.reconnect = self.enterContext(
            patch.object(automatic, "_reconnect", return_value=self.online)
        )
        self.verify = self.enterContext(
            patch.object(automatic, "_verify_profile_ip", return_value=("1.1.1.1", None))
        )

    def test_boot_opt_in_with_proxy_then_manual_down(self):
        automatic.tick("office")
        self.reconnect.assert_not_called()
        automatic.configure(self.profile, "on", "profile")
        self.enable.assert_called_once_with("enable", "vpn-manager-auto@office.timer")
        self.units.assert_not_called()
        automatic.tick("office")
        self.reconnect.assert_called_once_with(self.profile, Issue.TUNNEL, rotate_endpoint=False)
        self.assertTrue(automatic.proxy.requested("office"))
        automatic.pause("office")
        self.clock.return_value += 200
        automatic.tick("office")
        self.reconnect.assert_called_once()
        self.assertEqual(automatic.configure(self.profile, "status", "")["autostart"], "profile")

    def test_recovers_after_six_failures_and_resets_the_schedule(self):
        automatic.begin(self.profile, "profile")
        self.reconnect.side_effect = [self.offline] * 6 + [self.online]
        automatic.tick("office")
        for index, delay in enumerate((20, 40, 80, 120, 300, 300, 300), 1):
            retry = automatic._state("office")
            actual_delay = retry.due - self.clock.return_value
            if index == 5:
                self.assertGreaterEqual(actual_delay, delay)
                self.assertLess(actual_delay, delay + 60)
            else:
                self.assertEqual(actual_delay, delay)
            self.clock.return_value = retry.due - 1
            automatic.tick("office")
            self.assertEqual(self.reconnect.call_count, index - 1)
            self.clock.return_value += 1
            automatic.tick("office")
            self.assertEqual(self.reconnect.call_count, index)
        self.verify.assert_called_once_with(self.profile, self.online.address)
        self.assertEqual(
            automatic._state("office"),
            automatic.Retry("profile", connected_at=self.clock.return_value),
        )

    def test_exhausted_state_from_previous_version_reenters_monitoring(self):
        config.write_json(
            config.RUNTIME_DIR / "vpm-office.retry.json",
            {"mode": "profile", "attempts": 4, "due": 25},
        )
        automatic.tick("office")
        self.reconnect.assert_not_called()
        state = automatic._state("office")
        self.assertEqual(state.attempts, 4)
        self.assertGreaterEqual(state.due, 400)
        report = automatic.configure(self.profile, "status", "")
        self.assertEqual(report["reconnect"], "waiting")
        self.assertEqual(report["reconnect_reason"], Issue.LINK)
        self.assertIsNotNone(report["reconnect_next_retry"])
        self.clock.return_value = state.due
        automatic.tick("office")
        self.reconnect.assert_called_once()
        self.assertEqual(
            automatic._state("office"), automatic.Retry("profile", connected_at=state.due)
        )

    def test_due_profiles_are_spread_while_a_neighbor_stays_healthy(self):
        profiles = [self.profile] + [
            self.store.add(f"lab-{index}", wireguard_fixture(), "", str(1081 + index))
            for index in range(3)
        ]
        online = {"lab-2"}
        self.observe.side_effect = lambda profile: (
            self.online if profile.name in online else self.offline
        )
        for profile in profiles:
            automatic.begin(profile, "profile")
            if profile.name != "lab-2":
                automatic._save(profile.name, automatic.Retry("profile", 3, 100, Issue.LINK))

        def recover(profile, issue, *, rotate_endpoint):
            if self.clock.return_value == 100:
                return self.offline
            online.add(profile.name)
            return self.online

        self.reconnect.side_effect = recover
        for profile in profiles:
            automatic.tick(profile.name)
        due = {automatic._state(profile.name).due: profile.name for profile in profiles[:-1]}
        self.assertEqual(len(due), 3)
        self.assertEqual(self.reconnect.call_count, 3)
        for timestamp, name in sorted(due.items()):
            self.clock.return_value = timestamp
            for profile in profiles:
                automatic.tick(profile.name)
            self.assertEqual(self.reconnect.call_args.args[0].name, name)
        self.assertEqual(self.reconnect.call_count, 6)
        self.assertEqual(automatic._state("lab-2"), automatic.Retry("profile"))

    def test_disconnect_wins_between_observation_and_due_attempt(self):
        automatic.begin(self.profile, "profile")
        original = automatic._needs_update

        def pause_after_observation(name):
            result = original(name)
            automatic.pause(name)
            return result

        automatic._save("office", automatic.Retry("profile", 3, 100, Issue.LINK))
        with patch.object(automatic, "_needs_update", side_effect=pause_after_observation):
            automatic.tick("office")
        self.reconnect.assert_not_called()
        self.assertEqual(automatic._state("office"), automatic.Retry("down"))

    def test_busy_recovery_preserves_the_due_attempt(self):
        automatic.begin(self.profile, "profile")
        state = automatic.Retry("profile", 2, 100, Issue.LINK)
        automatic._save("office", state)
        self.reconnect.side_effect = BusyError("Busy")
        with self.assertRaises(BusyError):
            automatic.tick("office")
        self.assertEqual(automatic._state("office"), state)

    def test_long_retry_delay_starts_after_slow_failure(self):
        automatic.begin(self.profile, "profile")
        automatic._save("office", automatic.Retry("profile", 4, 100, Issue.LINK))

        def fail(*args, **kwargs):
            self.clock.return_value = 145
            return self.offline

        self.reconnect.side_effect = fail
        automatic.tick("office")
        self.assertEqual(automatic._state("office").due, 445)

    def test_public_ip_unavailable_does_not_restart_a_healthy_profile(self):
        automatic.begin(self.profile, "profile")
        automatic._save("office", automatic.Retry("profile", 1, 100, Issue.LINK))
        self.verify.return_value = (None, Issue.IP)
        automatic.tick("office")
        self.observe.return_value = self.online
        self.clock.return_value += 300
        automatic.tick("office")
        self.verify.assert_called_once()
        self.reconnect.assert_called_once()
        status = automatic.configure(self.profile, "status", "")
        self.assertEqual(status["reconnect"], "monitoring")
        self.assertEqual(status["reconnect_reason"], Issue.IP)

    def test_proxy_request_survives_failed_explicit_connect(self):
        from vpn_manager.services import connections

        self.units.side_effect = VpnError("start failed")
        with (
            patch.object(automatic.systemd, "service_state", return_value="inactive"),
            self.assertRaisesRegex(VpnError, "start failed"),
        ):
            connections.start(self.profile, retain_proxy_request=True)
        self.assertTrue(automatic.proxy.requested("office"))

    def connect_for_schedule(self, profile):
        duplicate_ip.save_setting(profile.name, False)
        automatic.begin(profile, "profile")
        connections._wanted_file(profile.name).touch()
        automatic.record_connection(profile.name)
        self.observe.return_value = self.online

    def test_schedule_default_off_and_custom_validation(self):
        self.connect_for_schedule(self.profile)
        self.assertEqual(
            automatic.schedule_status("office")["scheduled_reconnect"]["status"], "off"
        )
        self.clock.return_value = 100_000
        automatic.tick("office")
        self.reconnect.assert_not_called()
        for (setting, _), seconds in zip(
            schedule.PRESETS, (1800, 3600, 10800, 21600, 43200, 86400), strict=True
        ):
            self.assertEqual(schedule.parse(setting), seconds)
        self.assertEqual(schedule.parse("7m"), 420)
        self.assertEqual(schedule.parse("2h"), 7200)
        for setting in ("", "0m", "-1h", "1.5h", "1h30m", "9" * 5000 + "h"):
            with self.subTest(setting=setting[:20]), self.assertRaises(InputError):
                automatic.configure_schedule("office", setting)
        self.assertEqual(schedule.interval("office"), 0)

    def test_a_saved_interval_remains_readable_as_the_wall_clock_advances(self):
        setting = "65000000h"
        with patch.object(schedule, "datetime") as clock:
            clock.now.return_value = datetime(2026, 1, 1, tzinfo=UTC)
            automatic.configure_schedule("office", setting)
            clock.now.return_value = datetime(3000, 1, 1, tzinfo=UTC)
            self.assertEqual(schedule.interval("office"), 65000000 * 3600)
            with self.assertRaises(InputError):
                schedule.parse(setting)

    def test_schedule_changes_anchor_only_when_either_deadline_has_passed(self):
        self.connect_for_schedule(self.profile)
        self.clock.return_value = 600
        automatic.configure_schedule("office", "30m")
        self.assertEqual(automatic._state("office").scheduled_since, 100)
        self.clock.return_value = 1800
        automatic.tick("office")
        self.reconnect.assert_not_called()
        automatic.configure_schedule("office", "1h")
        self.assertEqual(automatic._state("office").scheduled_since, 100)
        self.clock.return_value = 4000
        automatic.configure_schedule("office", "6h")
        self.assertEqual(automatic._state("office").scheduled_since, 4000)
        self.clock.return_value = 4480
        automatic.configure_schedule("office", "7m")
        self.assertEqual(automatic._state("office").scheduled_since, 4480)
        self.clock.return_value = 4900
        automatic.configure_schedule("office", "off")
        automatic.tick("office")
        self.reconnect.assert_not_called()

    def test_due_profiles_restart_once_and_leave_an_off_neighbor_healthy(self):
        names = ["office", "lab", "neighbor"]
        for index, name in enumerate(names):
            profile = (
                self.profile
                if index == 0
                else self.store.add(name, wireguard_fixture(), "", str(1080 + index))
            )
            self.connect_for_schedule(profile)
            if name != "neighbor":
                automatic.configure_schedule(name, "30m")

        self.clock.return_value = 10_000
        for name in names * 2:
            automatic.tick(name)
        self.assertEqual([call.args[0].name for call in self.reconnect.call_args_list], names[:2])
        for name in names[:2]:
            status = automatic.schedule_status(name)["scheduled_reconnect"]
            self.assertEqual(status["status"], "scheduled")
            self.assertEqual(status["before_ip"], "1.1.1.1")
            self.assertEqual(status["after_ip"], "1.1.1.1")
            self.assertIsNotNone(status["next_at"])
            self.assertEqual(automatic._state(name).scheduled_since, 10_000)
        self.assertEqual(automatic._state("neighbor"), automatic.Retry("profile", connected_at=100))

    def test_offline_and_reboot_wait_for_connection_without_changing_autostart(self):
        name = "office"
        automatic.configure_schedule(name, "30m")
        self.clock.return_value = 5000
        automatic.tick(name)
        self.reconnect.assert_not_called()
        self.connect_for_schedule(self.profile)
        automatic.pause(name)
        connections._wanted_file(name).unlink()
        self.clock.return_value = 10_000
        automatic.tick(name)
        automatic.restore_intent(name, None)
        self.clock.return_value = 10
        automatic.tick(name)
        self.reconnect.assert_not_called()
        setting = automatic.schedule_status(name)["scheduled_reconnect"]
        self.assertEqual(setting["interval_seconds"], 1800)
        self.assertEqual(setting["status"], "paused")
        self.assertIsNone(automatic._setting(name))
        self.connect_for_schedule(self.profile)
        self.clock.return_value = 1809
        automatic.tick(name)
        self.reconnect.assert_not_called()
        self.clock.return_value = 1810
        automatic.tick(name)
        self.reconnect.assert_called_once()

    def test_scheduled_failure_uses_9a_then_rearms_with_verified_new_ip(self):
        self.connect_for_schedule(self.profile)
        automatic.configure_schedule("office", "30m")
        self.clock.return_value = 1900
        self.reconnect.side_effect = [VpnError("restart failed"), self.online]
        self.verify.side_effect = [("1.1.1.1", None), ("8.8.8.8", None)]
        automatic.tick("office")
        state = automatic._state("office")
        self.assertTrue(state.scheduled_pending)
        self.assertEqual((state.attempts, state.due, state.reason), (0, 1920, Issue.START))
        setting = automatic.schedule_status("office")["scheduled_reconnect"]
        self.assertEqual(setting["status"], "recovering")
        self.assertIsNone(setting["next_at"])
        self.observe.return_value = self.offline
        self.clock.return_value = 1919
        automatic.tick("office")
        self.reconnect.assert_called_once()
        self.clock.return_value = 1920
        automatic.tick("office")
        self.assertEqual(self.reconnect.call_count, 2)
        self.assertTrue(self.reconnect.call_args.kwargs["rotate_endpoint"])
        self.assertEqual(automatic._state("office").scheduled_since, 1920)
        setting = automatic.schedule_status("office")["scheduled_reconnect"]
        self.assertEqual((setting["before_ip"], setting["after_ip"]), ("1.1.1.1", "8.8.8.8"))

    def test_due_schedule_defers_while_busy_or_recovering(self):
        self.connect_for_schedule(self.profile)
        automatic.configure_schedule("office", "30m")
        self.clock.return_value = 1900
        state = automatic._state("office")
        self.reconnect.side_effect = BusyError("Busy")
        with self.assertRaises(BusyError):
            automatic.tick("office")
        self.assertEqual(automatic._state("office"), state)
        automatic._save("office", replace(state, due=1920, reason=Issue.LINK))
        self.observe.return_value = self.offline
        automatic.tick("office")
        self.reconnect.assert_called_once()
        self.observe.return_value = self.online
        automatic.tick("office")
        self.reconnect.assert_called_once()
        self.assertEqual(automatic._state("office").scheduled_since, 1900)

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
            return self.online

        self.observe.side_effect = healthy
        automatic.tick("office")
        self.observe.assert_called_once()
        self.reconnect.assert_not_called()

    def test_unhealthy_monitor_cannot_write_under_reader_and_rechecks_health(self):
        automatic.begin(self.profile, "profile")
        with config.change_lock(config.LOCK_FILE, shared=True), self.assertRaises(BusyError):
            automatic.tick("office")
        self.assertEqual(automatic._state("office"), automatic.Retry("profile"))
        self.observe.side_effect = [self.offline, self.online]
        automatic.tick("office")
        self.assertEqual(automatic._state("office"), automatic.Retry("profile"))
        self.reconnect.assert_not_called()

    def test_main_monitor_shares_observation_and_respects_pending_recovery(self):
        automatic.begin(self.profile, "main")
        with (
            patch.object(
                main_vpn,
                "current",
                return_value=SimpleNamespace(profile="office", desired_up=True, kill_switch=True),
            ),
            patch.object(main_vpn, "automatic_health", return_value=self.online) as probe,
            config.change_lock(config.LOCK_FILE, shared=True),
            automatic.recovery.observation(),
        ):
            automatic.tick("office")
            probe.assert_called_once()
            automatic.recovery._journal().touch()
            with self.assertRaises(BusyError):
                automatic.tick("office")
            probe.assert_called_once()

    def test_off_restores_default_on_link_loss_during_existing_retry_delay(self):
        automatic.begin(self.profile, "main")
        retry = automatic.Retry("main", 5, 400, Issue.DNS)
        automatic._save("office", retry)
        guard = main_vpn.main_guard.Guard(("eth0",), (), False, False)
        main = main_vpn.MainVPN("office", "a" * 32, "192.0.2.1", guard, kill_switch=False)
        default = replace(main, guard=replace(guard, passthrough=True))
        with (
            patch.object(main_vpn, "current", return_value=main),
            patch.object(main_vpn, "automatic_health", return_value=self.offline),
            patch.object(main_vpn, "fallback", return_value=default) as fallback,
            patch.object(main_vpn, "reconnect") as reconnect,
        ):
            automatic.tick("office")
        fallback.assert_called_once_with(main, Issue.LINK)
        reconnect.assert_not_called()
        self.assertEqual(automatic._state("office"), retry)

    def test_slow_probe_does_not_block_other_monitors_or_readers(self):
        started, release = Event(), Event()

        def probe(profile):
            if profile.name == "p0":
                started.set()
                self.assertTrue(release.wait(5))
            return self.online

        self.observe.side_effect = probe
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
        self.assertEqual(self.observe.call_count, 60)
        self.reconnect.assert_not_called()

    def test_overlapping_operation_does_not_consume_attempt(self):
        automatic.begin(self.profile, "profile")
        with config.change_lock(config.LOCK_FILE), self.assertRaises(BusyError):
            automatic.tick("office")
        self.observe.assert_not_called()
        self.assertEqual(automatic._state("office"), automatic.Retry("profile"))

    def test_main_retry_failure_restores_closed_policy_using_saved_endpoint(self):
        token = "a" * 32
        guard = main_vpn.main_guard.Guard(("eth0",), (), True, False)
        state = main_vpn.MainVPN("office", token, "192.0.2.1", guard)
        profile = replace(self.profile, port=None)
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
            main_vpn.reconnect(state, profile)
        self.assertEqual(disconnect.call_count, 2)
        connect.assert_called_once_with(state, profile)
        release.assert_not_called()


class ProfileRecoveryTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(config, STATE_DIR=root, RUNTIME_DIR=root))
        self.store = ProfileStore(root)
        self.profile = self.store.add("office", wireguard_fixture(), "", "1080")
        self.stop = self.enterContext(patch.object(automatic.systemd, "stop_for_recovery"))
        self.start = self.enterContext(patch.object(automatic.systemd, "change_services"))
        self.states = self.enterContext(
            patch.object(automatic.systemd, "service_state", return_value="active")
        )
        self.link = self.enterContext(
            patch.object(automatic.namespace, "link_is_up", return_value=True)
        )
        self.guard = self.enterContext(
            patch.object(automatic.probes, "route_guard_present", return_value=True)
        )
        self.dns = self.enterContext(
            patch.object(automatic.probes, "lookup_probe_host", return_value="93.184.215.14")
        )
        self.socks = self.enterContext(
            patch.object(automatic.socks, "socks_responds", return_value=True)
        )
        self.enterContext(patch.object(connections, "check_key_available"))

    def test_off_reconnect_holds_on_before_publication(self):
        target = self.profile
        store = self.store
        first = store.add("first", wireguard_fixture(2), "", "1081")
        proxy.record_request(first)
        proxy.record_request(target)
        duplicate_ip.save_setting(target.name, False)
        for issue in (Issue.LINK, Issue.PROXY):
            listeners = {first.name}

            def publish(profile, listeners=listeners):
                self.assertEqual(listeners, set())
                listeners.add(profile.name)

            with (
                self.subTest(issue=issue),
                patch.object(automatic, "ProfileStore", return_value=store),
                patch.object(automatic.namespace, "resources_present", return_value=False),
                patch.object(automatic.probes, "public_ip", return_value="8.8.8.8"),
                patch.object(automatic.probes, "relay_public_ip", return_value="8.8.8.8"),
                patch.object(proxy, "hold", side_effect=listeners.remove),
                patch.object(proxy, "publish", side_effect=publish),
            ):
                if issue == Issue.LINK:
                    automatic._restart_profile(target)
                else:
                    automatic._reconnect(target, issue, rotate_endpoint=True)
                self.assertEqual(listeners, {target.name})
                self.assertEqual(duplicate_ip.state(first.name).duplicates, (target.name,))

    def test_proxy_only_recovery_leaves_tunnel_and_intent_in_place(self):
        proxy.record_request(self.profile)
        host, inner = proxy.proxy_units("office")

        def service_state(unit):
            if not self.start.called and unit == inner:
                return "failed"
            if self.stop.called and unit == host:
                return "inactive"
            return "active"

        self.states.side_effect = service_state
        self.assertEqual(automatic._observe_profile(self.profile).issue, Issue.PROXY)
        observed = automatic._reconnect(self.profile, Issue.PROXY, rotate_endpoint=True)
        self.stop.assert_called_once_with(host, inner)
        self.start.assert_called_once_with("start", inner)
        self.assertFalse(proxy.permitted("office"))
        self.assertEqual(observed.address, self.dns.return_value)
        self.assertTrue(proxy.requested("office"))
        with (
            patch.object(automatic.probes, "public_ip", return_value="1.1.1.1") as tunnel,
            patch.object(automatic.probes, "relay_public_ip", return_value="1.1.1.1") as relay,
        ):
            self.assertEqual(
                automatic._verify_profile_ip(self.profile, observed.address), ("1.1.1.1", None)
            )
            self.assertEqual(
                automatic._verify_profile_ip(self.profile, observed.address), ("1.1.1.1", None)
            )
            self.assertEqual(tunnel.call_count, 2)
            self.assertEqual(relay.call_count, 2)
            relay.assert_called_with("office")

    def test_stop_timeout_does_not_start_either_layer(self):
        proxy.record_request(self.profile)
        self.stop.side_effect = ServiceStopError(Issue.STOP)
        for issue in (Issue.PROXY, Issue.TUNNEL):
            with self.subTest(issue=issue), self.assertRaises(ServiceStopError):
                automatic._reconnect(self.profile, issue, rotate_endpoint=True)
        self.start.assert_not_called()
        self.assertTrue(proxy.requested("office"))

    def test_route_guard_is_checked_before_protected_probes(self):
        proxy.record_request(self.profile)
        self.guard.return_value = False
        self.assertEqual(automatic._observe_profile(self.profile).issue, Issue.ROUTE)
        self.dns.assert_not_called()
        self.socks.assert_not_called()

    def test_dns_only_failure_leaves_tunnel_running(self):
        self.dns.return_value = None
        with (
            patch.object(automatic, "time", return_value=1000),
            patch.object(automatic.probes, "last_handshake", return_value=998) as handshake,
        ):
            self.assertEqual(automatic._observe_profile(self.profile).issue, Issue.DNS)
            self.assertEqual(
                automatic._reconnect(self.profile, Issue.DNS, rotate_endpoint=True).issue,
                Issue.DNS,
            )
            handshake.return_value = None
            self.assertEqual(automatic._observe_profile(self.profile).issue, Issue.PEER)
        self.stop.assert_not_called()
        self.start.assert_not_called()

    def test_unrequested_proxy_stays_stopped_after_tunnel_recovery(self):
        self.socks.return_value = False
        observed = automatic._reconnect(self.profile, Issue.LINK, rotate_endpoint=True)
        self.assertEqual(observed.address, self.dns.return_value)
        self.start.assert_called_once_with("start", connections.network_unit("office"))
        self.assertFalse(proxy.requested("office"))
        self.socks.assert_not_called()

    def test_only_private_relay_starts_on_protected_link_before_dns_is_ready(self):
        proxy.record_request(self.profile)
        self.dns.return_value = None
        with patch.object(automatic.probes, "last_handshake", return_value=None):
            observed = automatic._reconnect(self.profile, Issue.LINK, rotate_endpoint=False)
        self.assertEqual(observed.issue, Issue.PEER)
        self.assertEqual(
            [item.args for item in self.start.call_args_list],
            [
                ("start", connections.network_unit("office")),
                ("start", proxy.proxy_units("office")[1]),
            ],
        )
        self.assertFalse(proxy.permitted("office"))

    def test_endpoint_rotation_tracks_last_address_across_dns_order_changes(self):
        hostname = "vpn.example.com"
        profile = replace(
            self.profile, wireguard=replace(self.profile.wireguard, endpoint_host=hostname)
        )
        endpoints = [
            b"10.0.0.3 STREAM\n10.0.0.3 DGRAM\n10.0.0.2 STREAM\n",
            b"10.0.0.2 STREAM\n127.0.0.1 STREAM\n10.0.0.3 STREAM\n10.0.0.4 STREAM\n",
            b"10.0.0.4 STREAM\n10.0.0.3 STREAM\n10.0.0.2 STREAM\n",
            b"",
            b"10.0.0.2 STREAM\n",
            b"10.0.0.2 STREAM\n",
            b"",
        ]
        with (
            patch.object(
                connections.wireguard,
                "run",
                side_effect=[
                    CompletedProcess([], 0 if answer else 2, stdout=answer) for answer in endpoints
                ],
            ) as resolve,
            patch.object(connections.namespace, "create_namespace") as create,
        ):
            connections.setup_network(profile)
            self.assertTrue(create.call_args.args[2].startswith("10.0.0.3:"))
            connections.start(profile, start_proxy=False, rotate_endpoint=True)
            for address in ("10.0.0.4", "10.0.0.2", "10.0.0.2", "10.0.0.2", "10.0.0.2"):
                connections.setup_network(profile)
                self.assertTrue(create.call_args.args[2].startswith(address + ":"))
            changed = replace(
                profile, wireguard=replace(profile.wireguard, endpoint_host="other.example")
            )
            with self.assertRaises(VpnError):
                connections.setup_network(changed)
            self.assertEqual(create.call_count, 6)
            self.assertEqual(resolve.call_args.args[0], ["getent", "ahosts", "other.example"])

    def test_fixed_ip_is_reused_without_resolving_hostname(self):
        profile = replace(
            self.profile, wireguard=replace(self.profile.wireguard, endpoint_host="198.51.100.8")
        )
        with patch.object(connections.wireguard, "run") as resolve:
            for _ in range(2):
                self.assertEqual(
                    connections._profile_endpoint(profile, rotate=True),
                    f"198.51.100.8:{profile.wireguard.endpoint_port}",
                )
            resolve.assert_not_called()
