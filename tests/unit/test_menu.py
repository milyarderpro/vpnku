import contextlib
import io
import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from vpn_manager import admin, cli
from vpn_manager.errors import BusyError, InputError, PermissionError
from vpn_manager.menu import Menu
from vpn_manager.menu_access import public_access
from vpn_manager.menu_profile import profile_actions, replacement
from vpn_manager.menu_terminal import Terminal
from vpn_manager.menu_views import dashboard_rows
from vpn_manager.services import connections


def demo_report():
    main = {
        "profile": "vpnmain",
        "connection": "verified",
        "protection": "active",
        "public_access": "automatic",
        "link_up": True,
        "dns_check": "passed",
        "public_ip": "203.0.113.21",
    }
    return {
        "main_vpn": main,
        "profiles": [
            {
                "profile": "vpn01",
                "label": "US LTM",
                "state": "healthy",
                "public_ip": "192.0.2.15",
                "tunnel_link": "up",
                "tunnel_unit": "active",
                "route_protected": True,
                "desired_up": True,
                "proxy_port": 1081,
                "proxy": "socks5://127.0.0.1:1081",
                "proxy_unit": "active",
                "dns_check": "passed",
                "proxy_dns_check": "passed",
            },
            {
                "profile": "vpn02",
                "label": "Singapore",
                "state": "inactive",
                "tunnel_unit": "inactive",
                "tunnel_link": "down",
                "desired_up": False,
                "proxy_port": None,
            },
            {
                "profile": "vpnmain",
                "label": "US NYC",
                "state": "healthy",
                "public_ip": "203.0.113.21",
                "tunnel_link": "up",
                "proxy_port": None,
            },
        ],
    }


def demo_profile(name):
    row = next(row for row in demo_report()["profiles"] if row["profile"] == name)
    return {
        **row,
        "endpoint": "wg.example.org:51820",
        "key_name": "demo-key",
        "autostart": "profile",
        "autostart_armed": True,
        "reconnect": "monitoring",
        "reconnect_attempts": 0,
    }


class MenuTests(unittest.TestCase):
    def test_report_pages_keep_wrapped_lines_and_allow_back(self):
        ui = Terminal("gum", no_color=True)
        ui.console.width = 10
        ui.console.height = 10
        with (
            patch.object(ui, "draw") as draw,
            patch.object(ui, "choose", side_effect=["next", "previous", None]),
        ):
            ui.page("TEST", "abcdefghijk", "last")
        pages = [[line.plain for line in call.args] for call in draw.call_args_list]
        self.assertEqual(pages[0], ["TEST · 1/2", "abcdefghij", "k"])
        self.assertEqual(pages[1], ["TEST · 2/2", "last"])
        self.assertEqual(pages[2], pages[0])

    def setUp(self):
        self.ui = Mock(spec=Terminal)
        self.ui.console = SimpleNamespace(width=80, height=24)
        self.ui.progress.side_effect = lambda _: contextlib.nullcontext()
        self.ui.countdown.side_effect = lambda _: contextlib.nullcontext()
        self.route = Mock(return_value=(demo_report(), 0))
        self.admin = Mock(side_effect=lambda args, _: (demo_profile(args[-1]), 0))
        self.menu = Menu(self.ui, self.route, self.admin, Mock())

    def test_progress_excludes_import_secrets_and_uses_profile_id_for_connect(self):
        self.admin.side_effect = None
        self.admin.return_value = ({}, 0)
        self.menu.change(
            "menu-data",
            "import-save",
            "secret-id",
            "key-name",
            "import",
            "-",
            "vpn05",
            data=b"private-config",
        )
        self.ui.progress.assert_called_once_with("Importing profile…")
        self.menu.change("menu-data", "profile", "up", "vpn05")
        self.ui.progress.assert_called_with("Connecting vpn05…")
        self.assertEqual(self.admin.call_count, 2)

    def test_import_progress_does_not_show_paths(self):
        self.menu.read_config("/private/customer.conf")
        self.ui.progress.assert_called_once_with("Reading configuration…")

    def test_menu_report_routes_keep_cli_flags_and_wait_context(self):
        menu = Menu(self.ui, cli._route, self.admin, Mock())
        with patch.object(cli, "_call_admin", return_value=({}, 0)) as call:
            for args in (
                ["status"],
                ["status", "--host-ip"],
                ["check", "--duplicates"],
                ["proxy", "list"],
                ["list", "--json"],
            ):
                menu.request(*args)
                call.assert_called_with(["menu-data", "report", *args], None)
                self.assertEqual(admin._menu_arguments(call.call_args.args[0]).menu_role, "report")
            cli._route(admin.parse_arguments(["status"]), ["status"])
            call.assert_called_with(["status"], None)

    def test_navigation_preserves_profile_id_and_does_not_probe_again(self):
        self.ui.choose.side_effect = ["vpn01", "down", "details", None, None]
        self.ui.confirm.return_value = False
        self.assertEqual(self.menu.run(), 0)
        self.route.assert_called_once()
        self.admin.assert_called_once_with(["menu-data", "profile", "info", "vpn01"], None)
        self.assertEqual(self.ui.choose.call_args.kwargs["selected"], "vpn01")
        self.ui.page.assert_called_once()
        choices = dict(self.ui.choose.call_args_list[1].args[0])
        self.assertIn("restart", choices)
        self.assertNotIn("delete", choices)

    def test_busy_status_can_refresh_without_using_stale_actions(self):
        self.route.side_effect = [({"message": "Busy"}, 4), (demo_report(), 0)]
        self.ui.choose.side_effect = [":refresh", None]
        self.assertEqual(self.menu.run(), 0)
        self.assertEqual(self.route.call_count, 2)
        self.assertEqual(
            dict(self.ui.choose.call_args_list[0].args[0]), {":refresh": "Refresh", ":exit": "Exit"}
        )

    def test_failed_mutation_is_not_retried_and_refreshes_actual_state(self):
        self.admin.side_effect = [
            (demo_profile("vpn02"), 0),
            ({"message": "Permission denied."}, 3),
            (demo_profile("vpn02"), 0),
        ]
        self.ui.choose.side_effect = ["vpn02", "up", None, None]
        self.assertEqual(self.menu.run(), 0)
        self.assertEqual(self.route.call_count, 2)
        self.assertEqual(
            [args[0][2] for args, _ in self.admin.call_args_list], ["info", "up", "info"]
        )
        self.assertEqual(self.ui.message.call_args.args[0], "Permission denied")

    def test_narrow_dashboard_preserves_order_and_omits_wide_columns(self):
        header, rows = dashboard_rows(demo_report(), 42)
        self.assertEqual([name for name, _ in rows], ["vpnmain", "vpn01", "vpn02"])
        contents = header + " ".join(label for _, label in rows)
        self.assertIn("1081", contents)
        self.assertIn("Offline", contents)
        self.assertNotIn("203.0.113.21", contents)
        self.assertNotIn("LOCATION", contents)
        self.assertTrue(all(len(label) <= 40 for _, label in rows))
        online, offline, _ = demo_report()["profiles"]
        self.assertEqual(dict(profile_actions(offline))["up"], "Connect")
        self.assertIn("delete", dict(profile_actions(offline)))
        self.assertNotIn("delete", dict(profile_actions(online)))
        offline["replacement_pending"] = True
        self.assertEqual(profile_actions(offline), [("down", "Recover profile")])

    def test_public_access_cancellation_has_no_write(self):
        request = Mock(
            side_effect=[
                {"public_access": "automatic", "main_configured": True},
                {"main_configured": True},
            ]
        )
        change = Mock()
        self.ui.choose.return_value = "disabled"
        self.ui.confirm.return_value = False
        public_access(self.ui, request, change)
        change.assert_not_called()
        self.assertEqual(request.call_args.args[-1], "--dry-run")

    def test_public_access_uses_actual_deadline_and_id_for_both_decisions(self):
        for decision, command in [("save", "confirm"), ("restore", "rollback"), (None, None)]:
            with self.subTest(decision=decision):
                transaction = "ab" * 16
                deadline = time.monotonic_ns() + 19_000_000_000
                request = Mock(
                    side_effect=[
                        {"public_access": "automatic", "main_configured": True},
                        {"main_configured": True},
                        {
                            "transaction_state": "confirmed"
                            if command == "confirm"
                            else "rolled_back"
                        },
                    ]
                )
                change = Mock(
                    return_value={
                        "transaction_state": "pending",
                        "deadline_ns": deadline,
                        "transaction_id": transaction,
                        "public_access": "restricted",
                    }
                )
                self.ui.choose.side_effect = ["restricted", decision]
                self.ui.confirm.return_value = True
                public_access(self.ui, request, change)
                self.assertEqual(change.call_args.args[-2:], ("restricted", "--apply"))
                self.ui.countdown.assert_called_with(deadline)
                self.assertLessEqual(self.ui.choose.call_args.kwargs["timeout_seconds"], 19)
                self.assertEqual(request.call_count, 3 if command else 2)
                if command:
                    request.assert_called_with(command, transaction)

    def test_replacement_uses_cli_preview_and_token(self):
        row = demo_report()["profiles"][0]
        before = {"label": "US LTM", "endpoint": "us.example:51820", "key_name": "old"}
        after = {**before, "key_name": "new", "client_public_key": "new-id"}
        request = Mock(
            side_effect=[
                {
                    "keys": [
                        {"name": "old", "public_key": "old-id", "profiles": []},
                        {"name": "new", "public_key": "new-id", "profiles": []},
                    ]
                },
                {
                    "changed": True,
                    "reconnect": True,
                    "before": before,
                    "after": after,
                    "confirmation": "a" * 16,
                },
            ]
        )
        self.ui.choose.side_effect = None
        self.ui.choose.return_value = "new-id"
        self.ui.confirm.return_value = True
        change = Mock(return_value={"reconnect": True})
        replacement(self.ui, request, change, row, {"key_name": "old"}, "key", set())
        request.assert_called_with("change-key", "vpn01", "new", "--dry-run")
        change.assert_called_once_with(
            "change-key", "vpn01", "new", "--apply", "--confirm=" + "a" * 16
        )


class MenuCompatibilityTests(unittest.TestCase):
    def test_json_has_one_error_object_without_opening_gum(self):
        with (
            patch.object(Terminal, "open") as launch,
            contextlib.redirect_stdout(io.StringIO()) as capture,
        ):
            self.assertEqual(cli.main(["menu", "--json"]), 2)
        launch.assert_not_called()
        self.assertEqual(len(capture.getvalue().splitlines()), 1)
        self.assertIn('"schema_version": 1', capture.getvalue())

    def test_root_nonterminal_and_missing_gum_are_rejected(self):
        with patch.object(os, "geteuid", return_value=0), self.assertRaises(PermissionError):
            Terminal.open(no_color=True)
        with (
            patch.object(os, "geteuid", return_value=1000),
            patch("vpn_manager.menu_terminal.shutil.which", return_value=None) as which,
        ):
            with patch("vpn_manager.menu_terminal.sys.stdin.isatty", return_value=False):
                with self.assertRaisesRegex(InputError, "interactive terminal"):
                    Terminal.open(no_color=True)
                which.assert_not_called()
            with patch.multiple(
                "vpn_manager.menu_terminal.sys", stdin=Mock(), stdout=Mock(), stderr=Mock()
            ):
                with self.assertRaisesRegex(InputError, "Install Gum"):
                    Terminal.open(no_color=True)
                which.assert_called_once_with("gum")

    def test_admin_revalidates_role_and_offline_delete(self):
        profile = SimpleNamespace(name="vpn01", replacement_pending=False)
        store = Mock()
        store.get.return_value = profile
        options = admin._menu_arguments(["menu-data", "profile", "delete", "vpn01"])
        with (
            patch.object(admin.main_vpn, "current", return_value=SimpleNamespace(profile="vpn01")),
            patch.object(connections, "stop") as stop,
            self.assertRaisesRegex(BusyError, "assignment changed"),
        ):
            admin._change("delete", options, store, b"")
        stop.assert_not_called()
        with (
            patch.object(admin.main_vpn, "current", return_value=None),
            patch.object(connections, "requested", return_value=True),
            patch.object(connections, "stop") as stop,
            self.assertRaisesRegex(BusyError, "Disconnect the profile"),
        ):
            admin._change("delete", options, store, b"")
        stop.assert_not_called()
        store.delete.assert_not_called()

    def test_literal_label_preserves_display_flag_like_text(self):
        options = admin._menu_arguments(["menu-data", "profile", "label", "vpn01", "--", "--json"])
        self.assertEqual(options.label, "--json")
        self.assertFalse(options.json)
