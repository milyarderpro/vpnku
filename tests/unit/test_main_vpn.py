import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.linux import main_guard, systemd, wireguard
from vpn_manager.services import connections, main_preview, main_vpn, recovery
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
        self.release = self.enterContext(patch.object(main_guard, "release"))
        self.enterContext(patch.object(main_guard, "index", return_value=None))
        self.health = self.enterContext(
            patch.object(
                main_vpn,
                "_health",
                return_value={"connection": "verified", "protection": "active"},
            )
        )

    def apply(self):
        return main_vpn.apply(self.profile.name, self.store)["transaction_id"]

    def test_hostname_before_timer_and_guard_before_connect(self):
        events = []

        def arm(token):
            self.assertEqual(config.read_json(self.journal)["transaction_id"], token)
            self.assertFalse(self.state.exists())
            events.append("timer")

        def firewall(guard, token):
            self.assertTrue(self.state.exists())
            self.assertEqual(config.read_json(self.state)["token"], token)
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
        self.disconnect.assert_called_once_with(self.guard, confirmed)
        self.release.assert_not_called()
        self.assertTrue(self.state.exists())
        self.assertTrue(main_vpn.boot())
        self.firewall.assert_called_with(self.guard, confirmed, None, before_network=True)
        self.queue_lan.assert_called_once()
        with patch.object(main_guard, "local_policy") as local:
            main_vpn.boot_lan()
        local.assert_called_once_with(self.guard)
        main_vpn.release()
        self.release.assert_called_once_with(self.guard, confirmed)

    def test_boot_guard_restart_keeps_an_existing_tunnel_binding(self):
        token = self.apply()
        recovery.finish(token, confirm=True)
        with patch.object(main_guard, "index", return_value=12):
            self.assertTrue(main_vpn.boot())
        self.firewall.assert_called_with(self.guard, token, 12, before_network=True)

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
