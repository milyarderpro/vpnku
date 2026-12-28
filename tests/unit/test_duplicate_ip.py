import fcntl
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager import config
from vpn_manager.errors import BusyError
from vpn_manager.errors import ReconnectIssue as Issue
from vpn_manager.services import automatic, connections, duplicate_ip, health, main_vpn, proxy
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
        self.enterContext(patch.object(proxy.namespace, "link_is_up", return_value=True))
        self.clock = self.enterContext(patch.object(automatic, "monotonic", return_value=100))
        self.enterContext(patch.object(duplicate_ip, "monotonic", side_effect=lambda: self.now))
        self.online = automatic.Observation(address="93.184.215.14")
        self.observe = self.enterContext(
            patch.object(automatic, "_observe_profile", return_value=self.online)
        )
        self.restart = self.enterContext(
            patch.object(automatic, "_reconnect", side_effect=self.reconnect)
        )
        self.enterContext(patch.object(health, "measure", side_effect=self.probe))
        self.publish = self.enterContext(patch.object(proxy, "publish", side_effect=self.allow))
        self.hold = self.enterContext(patch.object(proxy, "hold", side_effect=self.block))
        self.addresses = {}
        self.open = set()
        self.replacement_ip = None
        self.restart_seconds = 0

    @property
    def now(self):
        return self.clock.return_value

    def profile(self, name, key, started=None, address="8.8.8.8", *, connected=True, enabled=True):
        profile = self.store.add(name, wireguard_fixture(key), "", str(1080 + key))
        self.addresses[name] = address
        if not enabled:
            duplicate_ip.save_setting(name, False)
        if connected:
            automatic.begin(profile, "profile")
            if started is not None:
                with patch.object(duplicate_ip, "monotonic_ns", return_value=started):
                    duplicate_ip.record_start(name)
            connections._wanted_file(name).touch()
            proxy.record_request(profile)
        return profile

    def allow(self, profile):
        self.open.add(profile.name)
        proxy._permit(profile.name).touch()

    def block(self, name):
        self.open.discard(name)
        proxy.revoke(name)

    def probe(self, profile, *, require_proxy, probe_relay):
        self.assertTrue(probe_relay)
        connected = connections.requested(profile.name)
        return {
            "profile": profile.name,
            "desired_up": connected,
            "tunnel_unit": "active" if connected else "inactive",
            "tunnel_link": "up" if connected else "down",
            "proxy_listening": profile.name in self.open,
            "public_ip": self.addresses[profile.name] if connected else None,
        }

    def reconnect(self, profile, issue, *, rotate_endpoint):
        name = profile.name
        self.assertNotIn(name, self.open)
        self.clock.return_value += self.restart_seconds
        if self.replacement_ip:
            self.addresses[name] = self.replacement_ip
        return self.online

    def test_readers_during_each_audit_and_no_parallel_restart(self):
        first = self.profile("vpn01", 1, 10)
        self.allow(first)
        duplicate_ip.save(first.name, duplicate_ip.Resolution(status="online", address="8.8.8.8"))
        target = self.profile("vpn02", 2, 20)
        neighbor = self.profile("vpn03", 3, 30, "9.9.9.9")
        self.allow(neighbor)
        measure = health.measure_all

        def inspect(profiles, **kwargs):
            with (
                config.change_lock(config.LOCK_FILE, shared=True),
                automatic.recovery.observation(),
            ):
                self.assertEqual(self.store.get(neighbor.name), neighbor)
                self.assertNotIn(target.name, self.open)
            with (
                patch.object(automatic, "_needs_update", return_value=True),
                self.assertRaises(BusyError),
            ):
                automatic.tick(target.name)
            return measure(profiles, **kwargs)

        with patch.object(health, "measure_all", side_effect=inspect) as audit:
            automatic.tick(target.name)
        self.assertEqual((audit.call_count, self.restart.call_count), (4, 3))
        self.assertEqual(self.open, {"vpn01", "vpn03"})

    def _overlap_conflict(self, *, rollback=False):
        winner = self.profile("vpn01", 1, 10)
        loser = self.profile("vpn02", 2, 20, "1.1.1.1")
        automatic.check_duplicates(winner.name, self.store)
        self.assertEqual(self.open, {winner.name, loser.name})
        self.hold.reset_mock()
        self.clock.return_value += 21
        self.addresses[loser.name] = self.addresses[winner.name]
        measure = health.measure_all
        waiting = Event()
        flock = fcntl.flock
        now = 0

        def overlap(profiles, **kwargs):
            reports = measure(profiles, **kwargs)
            if not self.restart.called:
                reader.enter_context(config.change_lock(config.LOCK_FILE, shared=True))
            return reports

        def observe_lock(file, mode):
            if Path(file.name) == config.LOCK_FILE and mode == fcntl.LOCK_EX:
                waiting.set()
            return flock(file, mode)

        def advance(seconds):
            nonlocal now
            now += seconds

        # Advance the old polling deadline without sleeping. The new writer
        # must queue for the real flock before we let the reader finish.
        with (
            patch.object(health, "measure_all", side_effect=overlap),
            patch.object(config, "time", SimpleNamespace(monotonic=lambda: now, sleep=advance)),
            patch.object(fcntl, "flock", side_effect=observe_lock),
            ThreadPoolExecutor(max_workers=1) as pool,
            ExitStack() as reader,
        ):
            tick = pool.submit(automatic.tick, loser.name)
            tick.add_done_callback(lambda _: waiting.set())
            self.assertTrue(waiting.wait(5))
            if tick.done():
                tick.result()
            self.hold.assert_not_called()
            self.restart.assert_not_called()
            # A stream of new readers cannot starve this conflict writer.
            with self.assertRaises(BusyError), config.change_lock(config.LOCK_FILE, shared=True):
                self.fail("reader passed a queued conflict")
            recovery = automatic.recovery
            if rollback:
                with patch.object(automatic.systemd, "arm_recovery_timer"):
                    pending = recovery.start_test(dry_run=False)
                    self.assertTrue(recovery.restore_pending(pending["transaction_id"]))
            else:
                with recovery.main_operation():
                    pass
            reader.close()
            tick.result(timeout=5)
        return winner, loser

    def test_rollback_during_reader_drain_invalidates_conflict(self):
        winner, loser = self._overlap_conflict(rollback=True)
        self.hold.assert_not_called()
        self.restart.assert_not_called()
        self.assertEqual(self.open, {winner.name, loser.name})

    def test_slow_reader_across_conflict_does_not_cancel_hold(self):
        winner, loser = self._overlap_conflict()
        self.assertEqual({call.args[0] for call in self.hold.call_args_list}, {loser.name})
        self.assertEqual(self.open, {winner.name})
        self.assertTrue(proxy.permitted(winner.name))
        self.assertFalse(proxy.permitted(loser.name))
        self.assertEqual(self.restart.call_count, 3)

    def test_stale_audit_cannot_publish_or_restart(self):
        target = self.profile("vpn01", 1, 10)
        peer = self.profile("vpn02", 2, 20, "1.1.1.1")
        measure = health.measure_all
        recovery = automatic.recovery

        def rollback():
            with patch.object(automatic.systemd, "arm_recovery_timer"):
                transaction = recovery.start_test(dry_run=False)
                self.assertTrue(recovery.restore_pending(transaction["transaction_id"]))

        def disconnect():
            automatic.pause(target.name)
            connections._wanted_file(target.name).unlink()

        def change(profiles, **kwargs):
            reports = measure(profiles, **kwargs)
            with config.change_lock(config.LOCK_FILE):
                mutation()
            return reports

        for mutation in (
            rollback,
            lambda: self.store.save(replace(peer, port=1234)),
            lambda: automatic.begin(peer, "main"),
            lambda: automatic.begin(peer, "profile"),
            lambda: duplicate_ip.record_start(peer.name),
            lambda: self.store.save(replace(target, port=1235)),
            lambda: proxy.revoke(peer.name),
            lambda: proxy.clear_request(target.name),
            lambda: duplicate_ip.save_setting(peer.name, False),
            disconnect,
        ):
            with (
                self.subTest(mutation=mutation),
                patch.object(health, "measure_all", side_effect=change) as audit,
            ):
                self.allow(peer)
                automatic.tick(target.name)
                audit.assert_called_once()
                self.assertEqual(duplicate_ip.state(target.name).status, "checking")
                self.publish.assert_not_called()
                self.restart.assert_not_called()
                self.assertEqual(self.open, {peer.name})

    def test_off_during_retry_discards_post_restart_conflict(self):
        self.profile("vpn01", 1, 10)
        target = self.profile("vpn02", 2, 20)
        measure = health.measure_all

        def change(profiles, **kwargs):
            reports = measure(profiles, **kwargs)
            if self.restart.called:
                with config.change_lock(config.LOCK_FILE):
                    duplicate_ip.save_setting(target.name, False)
                    duplicate_ip.clear(target.name)
            return reports

        with patch.object(health, "measure_all", side_effect=change):
            automatic.tick(target.name)
        self.restart.assert_called_once()
        self.assertEqual(duplicate_ip.state(target.name), duplicate_ip.Resolution())
        self.assertNotIn(target.name, self.open)

    def test_disconnect_during_scheduled_ip_check_cancels_restart(self):
        name = self.profile("vpn01", 1).name
        automatic.configure_schedule(name, "1m")
        self.clock.return_value += 61

        def cancel(*args):
            with config.change_lock(config.LOCK_FILE), automatic.recovery.main_operation():
                automatic.pause(name)
                connections._wanted_file(name).unlink()
            return "8.8.8.8", None

        with patch.object(automatic, "_verify_profile_ip", side_effect=cancel) as verify:
            automatic.tick(name)
        verify.assert_called_once()
        self.assertEqual(automatic._state(name).mode, "down")
        self.restart.assert_not_called()
        self.publish.assert_not_called()

    def test_disconnect_after_restart_cannot_restore_scheduled_success(self):
        name = self.profile("vpn01", 1).name
        automatic.configure_schedule(name, "1m")
        self.clock.return_value += 61

        def verify(*args):
            with config.change_lock(config.LOCK_FILE), automatic.recovery.main_operation():
                if self.restart.called:
                    automatic.pause(name)
                    connections.stop(name)
            return "8.8.8.8", None

        with patch.object(automatic, "_verify_profile_ip", side_effect=verify) as check:
            automatic.tick(name)
        self.assertEqual(check.call_count, 2)
        self.restart.assert_called_once()
        self.assertEqual(automatic._state(name), automatic.Retry("down"))
        self.publish.assert_not_called()

    def test_legacy_absence_defaults_on_and_explicit_off_persists(self):
        profile = self.profile("vpn01", 1, connected=False)
        self.assertTrue(duplicate_ip.enabled(profile.name))
        self.assertEqual(
            automatic.duplicate_status(profile.name)["auto_resolve_duplicate_ip"]["status"],
            "offline",
        )
        automatic.configure_duplicate_ip(profile, False, self.store)
        path = config.STATE_DIR / "vpm-vpn01.duplicate-ip.json"
        self.assertIs(config.read_json(path), False)
        duplicate_ip.clear(profile.name)
        self.assertFalse(duplicate_ip.enabled(profile.name))

    def test_immediate_probe_before_grant_and_recheck_after_uncertainty(self):
        profile = self.profile("vpn01", 1, address=None)
        automatic.check_duplicates(profile.name, self.store)
        self.publish.assert_not_called()
        self.assertEqual(duplicate_ip.state(profile.name).status, "blocked")
        self.addresses[profile.name] = "8.8.8.8"
        self.clock.return_value += 21
        automatic.tick(profile.name)
        self.publish.assert_called_once_with(profile)
        self.assertEqual(duplicate_ip.state(profile.name).status, "online")
        self.restart.assert_not_called()

    def test_legacy_conflict_uses_numeric_order_and_closes_before_measurement(self):
        first = self.profile("vpn2", 1)
        second = self.profile("vpn10", 2, 10)
        self.open.update((first.name, second.name))  # A v1.3.0 listener has no permit.
        probe = self.probe

        def verify(profile, **kwargs):
            self.assertNotIn(second.name, self.open)
            return probe(profile, **kwargs)

        with patch.object(health, "measure", side_effect=verify):
            self.replacement_ip = "1.1.1.1"
            automatic.tick(second.name)
        self.restart.assert_called_once_with(second, Issue.LINK, rotate_endpoint=False)
        self.assertEqual(self.open, {first.name, second.name})

    def test_equal_start_uses_number_then_name(self):
        self.profile("vpn10", 1, 100)
        self.profile("vpn2-b", 2, 100)
        self.profile("vpn2-a", 3, 100)
        self.assertEqual(duplicate_ip.keeps_connection(["vpn10", "vpn2-b", "vpn2-a"]), "vpn2-a")

    def test_live_conflict_preserves_oldest_and_unrelated_sessions(self):
        first = self.profile("vpn01", 1, 10)
        second = self.profile("vpn02", 2, 20, "1.1.1.1")
        neighbor = self.profile("vpn03", 3, 30, "9.9.9.9")
        automatic.check_duplicates(first.name, self.store)
        self.hold.reset_mock()
        self.addresses[second.name] = self.addresses[first.name]
        self.clock.return_value += 21
        automatic.tick(second.name)
        self.assertEqual(self.open, {first.name, neighbor.name})
        self.assertEqual({call.args[0] for call in self.hold.call_args_list}, {second.name})
        self.assertEqual(self.restart.call_count, 3)

    def test_off_and_main_are_preserved_even_when_newer(self):
        target = self.profile("vpn01", 1, 10)
        manual = self.profile("vpn02", 2, 20, enabled=False)
        self.allow(manual)
        main = {
            "profile": "main",
            "link_up": True,
            "connection": "verified",
            "protection": "active",
            "public_ip": "1.1.1.1",
        }
        self.enterContext(
            patch.object(main_vpn, "current", return_value=SimpleNamespace(profile="main"))
        )
        self.enterContext(patch.object(main_vpn, "status", return_value=main))
        self.replacement_ip = main["public_ip"]
        automatic.check_duplicates(target.name, self.store)
        self.assertEqual(self.restart.call_count, 3)
        self.assertEqual(self.open, {manual.name})
        self.assertEqual(duplicate_ip.state(target.name).duplicates, ("main",))

    def test_retry_delays_from_completion_and_continue_past_the_maximum_delay(self):
        self.profile("vpn01", 1, 10, enabled=False)
        second = self.profile("vpn02", 2, 20)
        self.restart_seconds = 5
        automatic.check_duplicates(second.name, self.store)
        self.assertEqual((self.restart.call_count, self.now), (3, 115))
        for attempts, delay in enumerate((30, 60, 120, 180, 300, 300, 300), 3):
            state = duplicate_ip.state(second.name)
            self.assertEqual((state.attempts, state.due), (attempts, self.now + delay))
            self.assertEqual(
                automatic.duplicate_status(second.name)["auto_resolve_duplicate_ip"]["status"],
                "blocked",
            )
            self.clock.return_value = state.due - 1
            automatic.tick(second.name)
            self.assertEqual(self.restart.call_count, attempts)
            self.clock.return_value += 1
            automatic.tick(second.name)
        self.replacement_ip = "1.1.1.1"
        self.clock.return_value = duplicate_ip.state(second.name).due
        automatic.tick(second.name)
        self.assertEqual(duplicate_ip.state(second.name).status, "online")
        self.assertEqual(duplicate_ip.state(second.name).attempts, 11)
        self.assertIn(second.name, self.open)

    def test_recheck_conflict_before_retry_and_reset_after_success(self):
        first = self.profile("vpn01", 1, 10, enabled=False)
        second = self.profile("vpn02", 2, 20)
        automatic.check_duplicates(second.name, self.store)
        self.addresses[first.name] = "1.1.1.1"
        self.clock.return_value = duplicate_ip.state(second.name).due
        automatic.tick(second.name)
        self.assertEqual(self.restart.call_count, 3)
        self.assertEqual(duplicate_ip.state(second.name).status, "online")
        self.addresses[first.name] = self.addresses[second.name]
        self.clock.return_value += 21
        automatic.tick(second.name)
        self.assertEqual(duplicate_ip.state(second.name).attempts, 3)

    def test_off_and_disconnect_cancel_while_waiting(self):
        self.profile("vpn01", 1, 10, enabled=False)
        target = self.profile("vpn02", 2, 20)
        automatic.check_duplicates(target.name, self.store)
        with patch.object(proxy, "start", side_effect=lambda profile, _: self.allow(profile)):
            automatic.configure_duplicate_ip(target, False, self.store)
        self.clock.return_value += 500
        automatic.tick(target.name)
        self.assertEqual(self.restart.call_count, 3)
        self.assertIn(target.name, self.open)

        with patch.object(proxy, "start"):
            automatic.configure_duplicate_ip(target, True, self.store)
        self.assertEqual(self.restart.call_count, 6)
        automatic.pause(target.name)
        connections._wanted_file(target.name).unlink()
        self.clock.return_value += 500
        automatic.tick(target.name)
        self.assertEqual(self.restart.call_count, 6)

    def test_switching_off_closes_the_conflicting_on_listener_before_publishing(self):
        first = self.profile("vpn01", 1, 10)
        target = self.profile("vpn02", 2, 20, "1.1.1.1")
        neighbor = self.profile("vpn03", 3, 30, "9.9.9.9")
        automatic.check_duplicates(first.name, self.store)
        self.addresses[target.name] = self.addresses[first.name]
        self.block(target.name)
        self.replacement_ip = "1.0.0.1"

        def publish(profile):
            if profile == target:
                self.assertNotIn(first.name, self.open)
                self.assertIn(neighbor.name, self.open)
            self.allow(profile)

        self.publish.side_effect = publish
        with (
            patch.object(proxy.probes, "route_guard_present", return_value=True),
            patch.object(proxy.probes, "relay_public_ip", return_value="8.8.8.8"),
            patch.object(
                proxy.probes,
                "public_ip",
                side_effect=lambda *, port: {first.port: "8.8.8.8", neighbor.port: "9.9.9.9"}[port],
            ),
            patch.object(
                proxy.systemd,
                "service_state",
                side_effect=lambda unit: (
                    "active" if unit.split("@")[1].split(".")[0] in self.open else "inactive"
                ),
            ),
        ):
            automatic.configure_duplicate_ip(target, False, self.store)
        self.assertFalse(duplicate_ip.enabled(target.name))
        self.assertEqual(self.open, {first.name, target.name, neighbor.name})

    def test_busy_attempt_is_retried_without_consuming_count(self):
        self.profile("vpn01", 1, 10, enabled=False)
        target = self.profile("vpn02", 2, 20)
        self.restart.side_effect = BusyError("Busy")
        with self.assertRaises(BusyError):
            automatic.check_duplicates(target.name, self.store)
        self.assertEqual(duplicate_ip.state(target.name).attempts, 0)
        self.assertNotIn(target.name, self.open)

    def test_stopped_proxy_is_never_published(self):
        profile = self.profile("vpn01", 1)
        proxy.clear_request(profile.name)
        automatic.check_duplicates(profile.name, self.store)
        self.publish.assert_not_called()
        self.assertEqual(duplicate_ip.state(profile.name).status, "online")

    def test_recovery_does_not_reset_duplicate_attempts(self):
        self.profile("vpn01", 1, 10, enabled=False)
        target = self.profile("vpn02", 2, 20)
        automatic.check_duplicates(target.name, self.store)
        normal = automatic._state(target.name)
        automatic._save(target.name, replace(normal, due=120, reason=Issue.LINK))
        self.clock.return_value = 120
        automatic.tick(target.name)
        self.assertEqual(duplicate_ip.state(target.name).attempts, 3)


if __name__ == "__main__":
    unittest.main()
