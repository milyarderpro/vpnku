import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from vpn_manager import config
from vpn_manager.arguments import parse_arguments
from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.linux import main_guard, main_network, systemd, wireguard
from vpn_manager.services import main_vpn, public_admin, recovery


class PublicAdminTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.multiple(
                config,
                STATE_DIR=root,
                RUNTIME_DIR=root,
                LOCK_FILE=root / "changes.lock",
                SETTINGS_FILE=root / "settings.json",
            )
        )
        config.write_json(config.SETTINGS_FILE, {"owner_uid": 1000})
        self.enterContext(patch.object(main_guard, "index", return_value=None))
        self.enterContext(patch.object(main_guard, "protected", return_value=True))
        self.enterContext(patch.object(main_guard, "require_uplink_rp_filter"))
        self.enterContext(patch.object(main_network, "public_admin_path", return_value=True))
        self.bindings = self.enterContext(
            patch.object(
                main_network,
                "automatic_public_bindings",
                return_value=(("eth0", "10.1.2.9"),),
            )
        )
        self.listener = self.enterContext(
            patch.object(main_network, "admin_listener", return_value=True)
        )
        self.firewall = self.enterContext(patch.object(main_guard, "firewall"))
        self.timer = self.enterContext(patch.object(systemd, "arm_recovery_timer"))
        self.enterContext(patch.object(systemd, "cancel_recovery_timer"))
        self.enterContext(patch.object(recovery, "BOOT_ID_FILE", root / "boot_id"))
        (root / "boot_id").write_text("b" * 32, encoding="ascii")
        self.route = False
        self.enterContext(
            patch.object(main_guard, "public_admin_route_present", side_effect=lambda: self.route)
        )
        self.enterContext(
            patch.object(main_guard, "public_admin_route", side_effect=self.set_route)
        )
        self.state = main_vpn.MainVPN(
            "main",
            "a" * 32,
            "192.0.2.7",
            main_guard.Guard(
                ("eth0",),
                (("eth0", "10.1.2.0/24"),),
                True,
                False,
            ),
        )
        # A state written before this feature must keep the exact default-off policy.
        config.write_json(
            root / "main.json",
            {
                "profile": self.state.profile,
                "token": self.state.token,
                "endpoint": self.state.endpoint,
                "guard": {
                    "uplinks": ["eth0"],
                    "local": [["eth0", "10.1.2.0/24"]],
                    "tailscale": True,
                    "ipv6": False,
                },
            },
        )

    def set_route(self, value):
        self.route = value

    def execute(self, *args):
        return public_admin.execute(parse_arguments(["public-admin", *args]))

    def grant(self, mode, *, source="198.51.100.3", port="2022"):
        return self.execute(
            "enable",
            "ssh",
            "--local",
            "10.1.2.9",
            "--interface",
            "eth0",
            "--port",
            port,
            "--source",
            source,
            mode,
        )

    def access(self, *args):
        return public_admin.execute(parse_arguments(["public-access", *args]))

    def test_offline_preference_has_no_network_mutations_and_rolls_back(self):
        (config.STATE_DIR / "main.json").unlink()
        before = {"public_access": "disabled", "main_configured": False}
        self.assertEqual(self.access("show"), before)
        self.assertTrue(self.access("set", "automatic", "--dry-run")["dry_run"])
        self.assertEqual(self.access("show"), before)
        self.timer.assert_not_called()
        token = self.access("set", "automatic", "--apply")["transaction_id"]
        self.assertEqual(self.access("show"), {**before, "public_access": "automatic"})
        recovery.finish(token, confirm=False)
        self.assertEqual(self.access("show"), before)
        self.assertIsNone(config.public_access_default())
        self.firewall.assert_not_called()
        self.bindings.assert_not_called()

    def test_menu_uses_journal_deadline_and_backend_restores_after_expiry(self):
        options = parse_arguments(["public-access", "set", "automatic", "--apply"])
        with patch.object(recovery.time, "monotonic_ns", return_value=10_000_000_000) as clock:
            result = public_admin.execute(options, expected_mode="disabled", expected_main=True)
            deadline = 10_000_000_000 + recovery.TIMEOUT_SECONDS * 1_000_000_000
            self.assertEqual(result["deadline_ns"], deadline)
            token = result["transaction_id"]
            self.timer.assert_called_once_with(token)
            clock.return_value = deadline
            with self.assertRaisesRegex(InputError, "deadline passed"):
                recovery.finish(token, confirm=True)
            self.assertTrue(recovery.restore_pending(token))
        self.assertEqual(self.access("show")["public_access"], "disabled")

    def test_menu_rejects_stale_preview_scope_and_mode(self):
        options = parse_arguments(["public-access", "set", "automatic", "--apply"])
        for mode, main in (("disabled", False), ("restricted", True)):
            with self.subTest(mode=mode, main=main), self.assertRaises(BusyError):
                public_admin.execute(options, expected_mode=mode, expected_main=main)
        self.timer.assert_not_called()
        self.firewall.assert_not_called()

    def test_legacy_active_grant_survives_modes_and_rollback(self):
        grant = main_guard.PublicAdmin("ssh", "eth0", "10.1.2.9", 2022, ("198.51.100.3/32",))
        legacy = replace(self.state.guard, public_admin=(grant,), track_public_admin=True)
        main_vpn.save(replace(self.state, guard=legacy))
        self.route = True
        self.assertEqual(self.access("show")["public_access"], "restricted")
        token = self.access("set", "automatic", "--apply")["transaction_id"]
        recovery.finish(token, confirm=True)
        self.assertEqual(main_vpn.require().guard.public_admin, (grant,))
        self.assertEqual(self.execute("list")["public_access"], "automatic")
        with self.assertRaisesRegex(InputError, "set restricted"):
            self.grant("--apply")
        token = self.access("set", "disabled", "--apply")["transaction_id"]
        self.assertFalse(self.route)
        recovery.finish(token, confirm=False)
        self.assertEqual(self.access("show")["public_access"], "automatic")
        self.assertEqual(config.public_access_default(), "automatic")
        token = self.access("set", "restricted", "--apply")["transaction_id"]
        recovery.finish(token, confirm=True)
        self.assertEqual(main_vpn.require().guard.public_admin, (grant,))
        self.assertTrue(self.route)

    def test_automatic_list_reports_mode_without_individual_grants(self):
        guard = public_admin.with_mode(self.state.guard, "automatic")
        main_vpn.save(replace(self.state, guard=guard))
        self.assertEqual(self.execute("list"), {"public_access": "automatic", "public_admin": []})
        self.firewall.assert_not_called()
        self.timer.assert_not_called()

    def test_unverified_uplink_refuses_preview_and_apply(self):
        self.bindings.return_value = ()
        for option in ("--dry-run", "--apply"):
            with self.subTest(option=option), self.assertRaisesRegex(VpnError, "IPv4 uplink"):
                self.access("set", "automatic", option)
        self.firewall.assert_not_called()
        self.timer.assert_not_called()

    def test_confirm_rechecks_path_and_rollback_closes_marked_flows(self):
        token = self.access("set", "automatic", "--apply")["transaction_id"]
        self.bindings.return_value = (("eth0", "10.1.2.10"),)
        with self.assertRaisesRegex(VpnError, "addresses changed"):
            recovery.finish(token, confirm=True)
        recovery.finish(token, confirm=False)
        guard = main_vpn.require().guard
        self.assertEqual(guard.public_mode, "disabled")
        self.assertTrue(guard.track_public_admin)
        self.assertFalse(self.route)

    def test_automatic_rules_match_only_original_ingress_and_confirmed_replies(self):
        guard = public_admin.with_mode(self.state.guard, "automatic")
        rules = main_guard._rules(guard, 5)
        ingress = next(rule for rule in rules["host_input"] if "ct mark set" in rule)
        self.assertIn('iifname "eth0" ip daddr { 10.1.2.9 }', ingress)
        self.assertIn("meta l4proto { tcp, udp } ct direction original", ingress)
        self.assertNotIn("dport", ingress)
        for rule, (protocol, ports) in zip(
            rules["public_admin_output"], main_guard.DNS_DESTINATIONS, strict=True
        ):
            self.assertIn("ct direction reply ct state established ct status confirmed", rule)
            self.assertIn(f"{protocol} dport != {ports}", rule)
        self.assertTrue(
            all(rule.startswith('oifname "eth0"') for rule in rules["public_admin_post"][:-1])
        )
        self.assertTrue(rules["public_admin_post"][-1].endswith("drop"))

    def test_preview_does_not_arm_timer_or_update_legacy_state(self):
        path = config.STATE_DIR / "main.json"
        before = path.read_bytes()
        self.assertEqual(main_vpn.current(), self.state)
        self.assertEqual(self.execute("list"), {"public_admin": []})
        self.assertEqual(
            self.grant("--dry-run")["public_admin"][0]["sources"], ("198.51.100.3/32",)
        )
        self.assertEqual(path.read_bytes(), before)
        self.firewall.assert_not_called()
        self.timer.assert_not_called()

    def test_rejects_wide_sources_missing_listener_and_direct_overlap(self):
        for source in ("0.0.0.0/0", "10.0.0.0/8", "100.64.0.1", "2001:db8::1"):
            with self.subTest(source=source), self.assertRaises(InputError):
                self.grant("--apply", source=source)
        self.listener.return_value = False
        with self.assertRaisesRegex(VpnError, "not listening"):
            self.grant("--apply")
        with (
            patch.object(main_guard, "routes_match", return_value=True),
            patch.object(
                main_vpn,
                "require",
                return_value=replace(
                    self.state, guard=replace(self.state.guard, destinations=("198.51.100.0/24",))
                ),
            ),
            self.assertRaisesRegex(InputError, "Direct"),
        ):
            self.grant("--apply")
        self.firewall.assert_not_called()
        self.timer.assert_not_called()

    def test_persist_confirm_revoke_and_restore_independently(self):
        first = self.grant("--apply")["transaction_id"]
        recovery.finish(first, confirm=True)
        rdp = self.execute(
            "enable",
            "xrdp",
            "--local",
            "10.1.2.9",
            "--interface",
            "eth0",
            "--port",
            "3389",
            "--source",
            "203.0.113.5",
            "--apply",
        )
        recovery.finish(rdp["transaction_id"], confirm=True)
        self.assertTrue(self.route)
        revoke = self.execute("disable", "ssh", "--apply")
        self.assertEqual([item["service"] for item in revoke["public_admin"]], ["xrdp"])
        self.assertTrue(recovery.restore_pending(revoke["transaction_id"]))
        self.assertEqual(
            [item["service"] for item in self.execute("list")["public_admin"]], ["ssh", "xrdp"]
        )

    def test_failed_publication_rolls_back_and_keeps_tagged_sessions_blocked(self):
        self.firewall.side_effect = (VpnError("nft failed"), None)
        with self.assertRaisesRegex(VpnError, "nft failed"):
            self.grant("--apply")
        self.assertFalse(self.route)
        self.assertFalse(main_vpn.current().guard.public_admin)
        self.assertTrue(main_vpn.current().guard.track_public_admin)
        self.assertFalse((config.STATE_DIR / "recovery.json").exists())

    def test_mark_separates_reply_from_original_dns_and_wireguard(self):
        grant = main_guard.PublicAdmin("ssh", "eth0", "10.1.2.9", 2022, ("198.51.100.3/32",))
        guard = replace(self.state.guard, public_admin=(grant,), track_public_admin=True)
        rules = main_guard._rules(guard, 5)
        mark = main_guard.PUBLIC_ADMIN_MARK
        self.assertFalse(int(mark, 16) & int(wireguard.TRANSPORT_MARK, 16))
        self.assertIn(
            'iifname "eth0" ip saddr { 198.51.100.3/32 } ip daddr 10.1.2.9 tcp dport 2022 '
            f"ct direction original ct state {{ new, established }} ct mark set ct mark | {mark} accept",
            rules["host_input"],
        )
        self.assertIn(
            f"ct direction reply ct state established ct mark & {mark} == {mark}",
            rules["public_admin_output"][0],
        )
        self.assertIn('oifname "eth0" ip saddr 10.1.2.9', rules["public_admin_post"][0])
        self.assertIn("tcp dport != { 53, 853, 5355 }", rules["host_output"][2])
        self.assertNotIn(mark, " ".join(rules["dns_output"]))
        self.assertNotIn(mark, " ".join(rules["bridge_forward"]))
        self.assertNotIn("public_admin_output", main_guard._rules(self.state.guard, 5))
