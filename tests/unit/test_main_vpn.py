import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, KeyConflictError, ReconnectIssue, VpnError
from vpn_manager.linux import main_guard, systemd, wireguard
from vpn_manager.services import (
    automatic,
    connections,
    duplicate_ip,
    main_preview,
    main_vpn,
    proxy,
    recovery,
)
from vpn_manager.services.profiles import ProfileStore
from vpn_manager.wg_config import parse_wireguard


class MainVPNTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(root / "profiles")
        self.store.directory.mkdir()
        self.profile = self.store.add(
            "primary",
            wireguard_fixture(endpoint="vpn.example:51820"),
            "",
            None,
        )
        self.enterContext(
            patch.multiple(
                config,
                STATE_DIR=root,
                RUNTIME_DIR=root,
                LOCK_FILE=root / "changes.lock",
                SETTINGS_FILE=root / "settings.json",
            )
        )
        self.journal = root / "recovery.json"
        self.state = root / "main.json"
        self.enterContext(patch.object(recovery, "_boot_id", return_value="b" * 32))
        self.clock = self.enterContext(patch.object(recovery.time, "monotonic_ns", return_value=1))
        self.enterContext(patch.object(main_preview, "candidate", return_value=self.profile))
        self.key_available = self.enterContext(patch.object(connections, "check_key_available"))
        self.enterContext(
            patch.object(
                main_preview,
                "inspect",
                return_value=main_preview.Host(
                    {},
                    ("eth-test", None),
                    {"lo": "loopback", "eth-test": "ether"},
                    False,
                ),
            )
        )
        self.enterContext(patch.object(systemd, "require_main_boot_guard"))
        self.enterContext(patch.object(systemd, "change_services"))
        self.queue_lan = self.enterContext(patch.object(systemd, "queue_main_lan"))
        self.enterContext(
            patch.object(
                main_vpn.main_network,
                "nftables_service_state",
                return_value="compatible",
            )
        )
        self.enterContext(patch.object(main_preview, "require_resolved_stub"))
        self.enterContext(patch.object(main_preview, "verify_proxy_transport"))
        self.guard = main_guard.Guard(("eth-test",), (), False, False)
        self.enterContext(patch.object(main_guard, "prepare", return_value=self.guard))
        self.resolve = self.enterContext(
            patch.object(
                wireguard,
                "endpoint_addresses",
                return_value=("198.51.100.7",),
            )
        )
        self.enterContext(
            patch("vpn_manager.linux.main_network.endpoint_state", return_value="uplink")
        )
        self.arm = self.enterContext(patch.object(systemd, "arm_recovery_timer"))
        self.cancel = self.enterContext(patch.object(systemd, "cancel_recovery_timer"))
        self.firewall = self.enterContext(patch.object(main_guard, "arm"))
        self.connect = self.enterContext(patch.object(main_guard, "connect"))
        self.disconnect = self.enterContext(patch.object(main_guard, "disconnect"))
        self.default = self.enterContext(patch.object(main_guard, "open_default"))
        self.release = self.enterContext(patch.object(main_guard, "release"))
        self.index = self.enterContext(patch.object(main_guard, "index", return_value=None))
        self.enterContext(patch.object(main_vpn, "ProfileStore", return_value=self.store))
        self.enterContext(patch.object(main_vpn.probes, "host_public_ip", return_value="8.8.4.4"))
        self.health = self.enterContext(
            patch.object(
                main_vpn,
                "_health",
                return_value={
                    "connection": "verified",
                    "protection": "active",
                    "public_ip": "8.8.4.4",
                },
            )
        )

    def apply(self):
        return main_vpn.apply(self.profile.name, self.store)["transaction_id"]

    def test_first_activation_holds_a_conflicting_proxy_while_recovery_is_pending(self):
        profile = self.store.add("lab-a", wireguard_fixture(2), "", "1081")
        connections._wanted_file(profile.name).touch()
        proxy.record_request(profile)
        proxy._permit(profile.name).touch()
        duplicate_ip.save(profile.name, duplicate_ip.Resolution(status="online", address="8.8.4.4"))

        def hold(name):
            self.assertTrue(self.journal.exists())
            proxy.revoke(name)

        def measure(*, port):
            self.assertEqual(port, profile.port)
            self.assertFalse(self.journal.exists())
            return "8.8.4.4"

        with (
            patch.object(systemd, "service_state", return_value="active"),
            patch.object(automatic.probes, "public_ip", side_effect=measure),
            patch.object(proxy, "hold", side_effect=hold) as stop,
            patch.object(automatic, "_reconnect") as restart,
        ):
            self.apply()
        stop.assert_called_once_with(profile.name)
        restart.assert_not_called()
        self.assertFalse(proxy.permitted(profile.name))
        self.assertEqual(duplicate_ip.state(profile.name).duplicates, (self.profile.name,))

    def test_hostname_before_timer_and_guard_before_connect(self):
        events = []

        def arm(token):
            self.assertEqual(config.read_json(self.journal)["transaction_id"], token)
            self.assertFalse(self.state.exists())
            events.append("timer")

        def firewall(guard, token):
            self.assertTrue(self.state.exists())
            state = config.read_json(self.state)
            self.assertEqual(state["token"], token)
            self.assertIs(state["kill_switch"], False)
            self.assertFalse(guard.passthrough)
            events.append("firewall")

        self.arm.side_effect = arm
        self.firewall.side_effect = firewall
        self.connect.side_effect = lambda *args: events.append("connect")
        token = self.apply()
        self.resolve.assert_called_once_with("vpn.example")
        self.connect.assert_called_once_with(
            self.guard,
            token,
            self.profile.wireguard,
            "198.51.100.7:51820",
        )
        self.assertEqual(events, ["timer", "firewall", "connect"])
        self.default.assert_not_called()

    def test_failed_apply_restores_owned_network_and_clears_transaction(self):
        self.connect.side_effect = VpnError("link failed")
        with self.assertRaisesRegex(VpnError, "link failed"):
            self.apply()
        self.release.assert_called_once_with(self.guard, self.arm.call_args.args[0])
        self.cancel.assert_called_once()
        self.assertFalse(self.state.exists())
        self.assertFalse(self.journal.exists())

    def test_key_conflict_blocks_main_activation_before_recovery_or_firewall(self):
        self.key_available.side_effect = BusyError(
            "Private key is already active on another profile."
        )
        with self.assertRaises(BusyError):
            self.apply()
        self.arm.assert_not_called()
        self.firewall.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_fresh_automatic_uses_the_single_main_activation_transaction(self):
        config.write_json(config.SETTINGS_FILE, {"owner_uid": 1000, "public_access": "automatic"})
        self.enterContext(
            patch.object(
                main_guard,
                "prepare",
                return_value=replace(
                    self.guard,
                    local=(("eth-test", "10.0.2.0/24"),),
                ),
            )
        )
        self.enterContext(
            patch.object(main_guard, "public_admin_route_present", return_value=False)
        )
        self.enterContext(patch.object(main_guard, "require_uplink_rp_filter"))
        self.enterContext(
            patch.object(
                main_vpn.main_network,
                "automatic_public_bindings",
                return_value=(("eth-test", "10.0.2.15"),),
            )
        )
        token = self.apply()
        guard = main_vpn.require().guard
        self.assertEqual(guard.public_mode, "automatic")
        self.assertEqual(config.read_json(self.journal)["changes"], {"main": True})
        self.arm.assert_called_once_with(token)
        recovery.finish(token, confirm=False)
        self.release.assert_called_once_with(guard, token)
        self.assertEqual(config.public_access_default(), "automatic")

    def test_failed_restore_keeps_state_for_timer_retry(self):
        self.connect.side_effect = VpnError("DNS failed")
        self.release.side_effect = VpnError("temporary restore failure")
        with self.assertRaisesRegex(VpnError, "temporary restore failure"):
            self.apply()
        self.assertTrue(self.state.exists())
        self.assertTrue(self.journal.exists())
        self.cancel.assert_not_called()
        self.release.side_effect = None
        self.assertTrue(recovery.restore_pending(self.arm.call_args.args[0]))
        self.assertFalse(self.state.exists())
        self.assertFalse(self.journal.exists())

    def test_cannot_confirm_unverified_connectivity_and_old_timer_is_safe(self):
        token = self.apply()
        self.health.return_value["connection"] = "down"
        with self.assertRaisesRegex(VpnError, "unverified"):
            recovery.finish(token, confirm=True)
        self.assertTrue(self.journal.exists())
        self.health.return_value["connection"] = "verified"
        recovery.finish(token, confirm=True)
        self.assertFalse(recovery.restore_pending(token))
        self.release.assert_not_called()

    def test_timeout_and_explicit_release_have_different_effects_from_down(self):
        token = self.apply()
        self.clock.return_value = recovery.TIMEOUT_SECONDS * 1_000_000_000 + 2
        with self.assertRaisesRegex(InputError, "deadline"):
            recovery.finish(token, confirm=True)
        with self.assertRaises(BusyError):
            main_vpn.profile_action("down", self.profile)
        self.assertTrue(recovery.restore_pending(token))
        self.release.assert_called_once_with(self.guard, token)
        self.release.reset_mock()
        confirmed = self.apply()
        recovery.finish(confirmed, confirm=True)
        main_vpn.profile_action("down", self.profile)
        self.default.assert_called_once_with(replace(self.guard, passthrough=True), confirmed)
        self.release.assert_not_called()
        self.assertTrue(self.state.exists())
        self.firewall.reset_mock()
        self.assertTrue(main_vpn.boot())
        self.firewall.assert_not_called()
        self.queue_lan.assert_called_once()
        main_vpn.release()
        self.release.assert_called_once_with(replace(self.guard, passthrough=True), confirmed)

    def test_manual_down_returns_to_default_network_and_keeps_identity(self):
        token = self.apply()
        recovery.finish(token, confirm=True)
        self.health.side_effect = lambda state, **_: {
            "protection": "default" if getattr(state.guard, "passthrough", False) else "active"
        }
        result = main_vpn.profile_action("down", self.profile)
        self.assertEqual(result["main_vpn"]["protection"], "default")
        self.assertEqual(main_vpn.require().token, token)

    def test_boot_guard_restart_keeps_an_existing_tunnel_binding(self):
        token = self.apply()
        recovery.finish(token, confirm=True)
        with patch.object(main_guard, "index", return_value=12):
            self.assertTrue(main_vpn.boot())
        self.firewall.assert_called_with(self.guard, token, 12, before_network=True)

    def test_manual_connect_keeps_recovery_armed_with_either_kill_switch_setting(self):
        token = self.apply()
        recovery.finish(token, confirm=True)
        self.connect.side_effect = VpnError("Endpoint unavailable")
        for setting in ("off", "on"):
            with self.subTest(setting=setting):
                main_vpn.profile_action("down", self.profile)
                if setting == "on":
                    main_vpn.profile_action("kill-switch", self.profile, "on")
                result = main_vpn.profile_action("up", self.profile)
                self.assertIn("Automatic recovery", result["warning"])
                self.assertTrue(main_vpn.require().desired_up)
                self.assertEqual(main_vpn.require().guard.passthrough, setting == "off")
                self.assertEqual(automatic._state("primary").mode, "main")

    def test_connect_reports_unverified_ip_without_removing_healthy_tunnel(self):
        token = self.apply()
        recovery.finish(token, confirm=True)
        self.index.return_value = 12
        self.health.return_value.update(connection="unverified", dns_check="passed", public_ip=None)
        result = main_vpn.profile_action("up", self.profile)
        self.assertEqual(result["main_vpn"]["connection"], "unverified")
        self.disconnect.assert_not_called()
        self.default.assert_not_called()

    def test_boot_honors_manual_disconnect_autostart_and_kill_switch(self):
        token = self.apply()
        recovery.finish(token, confirm=True)
        main_vpn.profile_action("down", self.profile)
        main_vpn.profile_action("kill-switch", self.profile, "on")
        with patch.object(main_vpn.automatic, "main_autostart") as armed:
            armed.return_value = False
            self.firewall.reset_mock()
            self.assertTrue(main_vpn.boot())
            self.firewall.assert_not_called()
            self.assertTrue(main_vpn.require().guard.passthrough)
            armed.return_value = True
            self.assertTrue(main_vpn.boot())
            self.firewall.assert_called_once_with(self.guard, token, None, before_network=True)
            main_vpn.profile_action("kill-switch", self.profile, "off")
            self.firewall.reset_mock()
            self.assertTrue(main_vpn.boot())
            self.firewall.assert_not_called()
            self.assertTrue(main_vpn.require().guard.passthrough)

    def test_legacy_state_defaults_to_guarded_without_rewriting_saved_settings(self):
        token = self.apply()
        recovery.finish(token, confirm=True)
        record = config.read_json(self.state)
        del record["desired_up"], record["kill_switch"], record["guard"]["passthrough"]
        config.write_json(self.state, record)
        state = main_vpn.require()
        self.assertTrue(state.desired_up and state.kill_switch)
        self.assertFalse(state.guard.passthrough)
        self.assertEqual(config.read_json(self.state), record)

    def _boot_after_disconnect(self, *, autostart: bool) -> None:
        main_vpn.profile_action("down", self.profile)
        automatic.configure(self.profile, "on" if autostart else "off", "main")
        # The boot keeps the saved Disconnect but starts with an empty runtime retry state.
        automatic.restore_intent(self.profile.name, None)
        self.assertTrue(main_vpn.boot())
        self.assertFalse(main_vpn.require().desired_up)
        self.connect.reset_mock()
        self.key_available.reset_mock()

    def test_main_autostart_recovers_after_key_conflict_with_previous_disconnect(self):
        recovery.finish(self.apply(), confirm=True)
        neighbor = self.store.add("neighbor", wireguard_fixture(2), "", "1080")
        automatic.begin(neighbor, "profile")
        proxy.record_request(neighbor)
        neighbor_intent = automatic._state(neighbor.name)
        for kill_switch in (True, False):
            with (
                self.subTest(kill_switch=kill_switch),
                patch.object(automatic, "ProfileStore", return_value=self.store),
                patch.object(systemd, "configure_timer"),
                patch.object(systemd, "timer_enabled", return_value=True),
                patch.object(
                    automatic,
                    "_observe_profile",
                    return_value=automatic.Observation(address="8.8.8.8"),
                ),
                patch.object(automatic, "_reconnect") as reconnect_neighbor,
                patch.object(main_vpn.probes, "main_public_ip", return_value="8.8.4.4"),
            ):
                main_vpn.profile_action("kill-switch", self.profile, "on" if kill_switch else "off")
                self._boot_after_disconnect(autostart=True)
                expected_guard = main_vpn.require().guard
                self.assertEqual(expected_guard.passthrough, not kill_switch)
                self.key_available.side_effect = KeyConflictError(
                    "Private key is already active on peer."
                )

                automatic.tick(self.profile.name)
                self.assertTrue(automatic._state(self.profile.name).blocked)
                self.assertEqual(main_vpn.require().guard, expected_guard)
                self.key_available.assert_called_once_with(self.profile, main=True)
                self.connect.assert_not_called()
                self.key_available.side_effect = None

                with patch.object(
                    main_vpn,
                    "automatic_health",
                    side_effect=(
                        automatic.Observation(ReconnectIssue.LINK),
                        automatic.Observation(address="93.184.215.14"),
                    ),
                ):
                    automatic.tick(self.profile.name)
                self.connect.assert_called_once_with(
                    self.guard,
                    main_vpn.require().token,
                    self.profile.wireguard,
                    "198.51.100.7:51820",
                )
                self.assertTrue(main_vpn.require().desired_up)
                self.assertEqual(main_vpn.require().kill_switch, kill_switch)
                retry = automatic._state(self.profile.name)
                self.assertIsNotNone(retry.connected_at)
                self.assertEqual(replace(retry, connected_at=None), automatic.Retry("main"))

                automatic.tick(neighbor.name)
                reconnect_neighbor.assert_not_called()
                self.assertEqual(automatic._state(neighbor.name), neighbor_intent)
                self.assertTrue(proxy.requested(neighbor.name))

    def test_disconnect_during_key_conflict_pauses_main_autostart_until_next_boot(self):
        recovery.finish(self.apply(), confirm=True)
        with (
            patch.object(automatic, "ProfileStore", return_value=self.store),
            patch.object(systemd, "configure_timer"),
            patch.object(systemd, "timer_enabled", return_value=True),
        ):
            self._boot_after_disconnect(autostart=True)
            self.key_available.side_effect = KeyConflictError(
                "Private key is already active on peer."
            )
            automatic.tick(self.profile.name)
            self.assertTrue(automatic._state(self.profile.name).blocked)
            main_vpn.profile_action("down", self.profile)

            self.key_available.side_effect = None
            automatic.tick(self.profile.name)
            self.key_available.assert_called_once_with(self.profile, main=True)
            self.connect.assert_not_called()
            self.assertEqual(automatic._state(self.profile.name), automatic.Retry("down"))
            self.assertFalse(main_vpn.require().desired_up)
            self.assertTrue(main_vpn.require().guard.passthrough)

    def test_main_autostart_off_stays_disconnected_after_boot(self):
        recovery.finish(self.apply(), confirm=True)
        with (
            patch.object(systemd, "configure_timer"),
            patch.object(systemd, "timer_enabled", return_value=True),
        ):
            automatic.configure(self.profile, "on", "main")
            self._boot_after_disconnect(autostart=False)
        automatic.tick(self.profile.name)
        self.key_available.assert_not_called()
        self.connect.assert_not_called()
        self.assertIsNone(automatic._state(self.profile.name))
        self.assertTrue(main_vpn.require().guard.passthrough)

    def test_independent_recovery_restores_interrupted_location_and_intent(self):
        token = self.apply()
        recovery.finish(token, confirm=True)
        self.index.return_value = 12
        other = replace(
            self.profile,
            wireguard=parse_wireguard(wireguard_fixture(2, endpoint="us.example:51820")),
            key_id=None,
        )
        original = main_vpn.require()
        candidate = replace(original, endpoint="198.51.100.20")

        with (
            patch.object(main_vpn, "_use_profile", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
            recovery.main_operation(),
        ):
            main_vpn.replace_profile(self.store, self.profile, other, original, candidate)
        self.assertEqual(main_vpn.require(), candidate)
        self.assertNotEqual(self.store.get(self.profile.name).key_id, self.profile.key_id)
        journal = self.journal.read_text()
        self.assertNotIn(self.profile.wireguard.private_key, journal)
        self.assertNotIn(other.wireguard.private_key, journal)
        with patch.object(
            main_vpn,
            "automatic_health",
            return_value=main_vpn.automatic.Observation(address="8.8.4.4"),
        ):
            self.assertTrue(recovery.restore_pending())
        self.assertEqual(main_vpn.require(), original)
        self.assertEqual(self.store.get(self.profile.name), self.profile)
        self.assertFalse(self.journal.exists())

    def test_synchronous_rollback_accepts_the_in_memory_policy_snapshot(self):
        token = self.apply()
        recovery.finish(token, confirm=True)
        self.index.return_value = 12
        original = main_vpn.require()
        candidate = replace(original, endpoint="198.51.100.20")
        other = replace(self.profile, wireguard=parse_wireguard(wireguard_fixture(2)), key_id=None)
        with (
            patch.object(main_vpn, "_verify_online", side_effect=VpnError("New VPN unavailable")),
            patch.object(
                main_vpn,
                "automatic_health",
                return_value=main_vpn.automatic.Observation(address="8.8.4.4"),
            ),
            self.assertRaisesRegex(VpnError, "Previous VPN restored"),
            recovery.main_operation(),
        ):
            main_vpn.replace_profile(self.store, self.profile, other, original, candidate)
        self.assertEqual(main_vpn.require(), original)
        self.assertEqual(self.store.get(self.profile.name), self.profile)
        self.assertFalse(self.journal.exists())

    def test_timer_failure_refuses_all_network_mutation(self):
        self.arm.side_effect = VpnError("timer failed")
        with self.assertRaisesRegex(VpnError, "timer failed"):
            self.apply()
        self.firewall.assert_not_called()
        self.connect.assert_not_called()
        self.release.assert_not_called()
        self.assertFalse(self.state.exists())
        self.assertFalse(self.journal.exists())

    def test_proxy_reconnect_uses_pinned_address_when_dns_is_blocked(self):
        proxy = self.store.add(
            "proxy",
            wireguard_fixture(2, endpoint="proxy.example:51820"),
            "",
            "1081",
        )
        with patch.object(connections.namespace, "create_namespace") as create:
            connections.setup_network(proxy)
            self.resolve.side_effect = VpnError("DNS unavailable")
            connections.setup_network(proxy)
        self.assertEqual(create.call_count, 2)
        self.assertEqual(create.call_args.args[2], "198.51.100.7:51820")
        changed = replace(
            proxy,
            wireguard=parse_wireguard(
                wireguard_fixture(2, endpoint="different.example:51820"),
            ),
        )
        with self.assertRaisesRegex(VpnError, "DNS unavailable"):
            connections.setup_network(changed)
