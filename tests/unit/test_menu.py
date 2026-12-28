import contextlib
import io
import os
import time
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from rich.text import Text
from test_profiles import wireguard_fixture

from vpn_manager import admin, cli
from vpn_manager.errors import BusyError, InputError, PermissionError
from vpn_manager.menu import Menu
from vpn_manager.menu_access import public_access
from vpn_manager.menu_profile import connection, delete_profile, profile_actions, replacement
from vpn_manager.menu_terminal import Terminal
from vpn_manager.menu_views import dashboard_rows
from vpn_manager.services import connections
from vpn_manager.services.profiles import Profile
from vpn_manager.wg_config import parse_wireguard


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
                "is_connected": True,
                "health_config_id": "vpn01-config",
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
                "health_config_id": "vpn02-config",
                "proxy_port": None,
                "proxy_unit": None,
                "public_ip": None,
                "is_connected": False,
            },
            {
                "profile": "vpnmain",
                "label": "US NYC",
                "state": "healthy",
                "public_ip": "203.0.113.21",
                "tunnel_link": "up",
                "proxy_port": None,
                "tunnel_unit": None,
                "desired_up": True,
            },
        ],
    }


def demo_profile(name):
    row = next(row for row in demo_report()["profiles"] if row["profile"] == name)
    return {
        **row,
        "endpoint": "wg.example.org:51820",
        "key_name": "demo-key",
        "key_id": "demo-key-id",
        "autostart": "profile",
        "autostart_armed": True,
        "reconnect": "monitoring",
        "reconnect_attempts": 0,
        "reconnect_next_retry": None,
        "scheduled_reconnect": {
            "interval_seconds": 0,
            "status": "off",
            "next_at": None,
            "before_ip": None,
            "after_ip": None,
        },
        "auto_resolve_duplicate_ip": {
            "enabled": False,
            "status": "off",
            "duplicates": [],
            "attempts": 0,
        },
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
        self.ui.choose.side_effect = ["vpn01", "details", None, None]
        self.assertEqual(self.menu.run(), 0)
        self.route.assert_called_once()
        self.admin.assert_called_once_with(["menu-data", "profile", "info", "vpn01"], None)
        self.assertEqual(self.ui.choose.call_args.kwargs["selected"], "vpn01")
        self.ui.page.assert_called_once()
        choices = dict(self.ui.choose.call_args_list[1].args[0])
        self.assertIn("restart", choices)
        self.assertNotIn("delete", choices)

    def test_unchanged_reopen_reads_metadata_without_probing_again(self):
        self.ui.choose.side_effect = ["vpn01", "back", "vpn01", None, None]
        self.assertEqual(self.menu.run(), 0)
        self.route.assert_called_once()
        info = call(["menu-data", "profile", "info", "vpn01"], None)
        self.assertEqual(self.admin.call_args_list, [info, info])

    def test_reopen_rechecks_health_after_external_endpoint_or_key_change(self):
        for fields in (
            {"endpoint": "new.example.org:51820"},
            {"key_name": "new-key", "key_id": "new-key-id"},
        ):
            with self.subTest(fields=fields):
                self.setUp()
                original = demo_profile("vpn01")
                changed = {**original, **fields, "health_config_id": "changed-config"}
                measured = {
                    **changed,
                    "public_ip": "192.0.2.29",
                    "checked_at": "2026-12-28T12:00:00+00:00",
                }
                self.admin.side_effect = [
                    (original, 0),
                    (changed, 0),
                    ({**changed, "health": measured}, 0),
                ]
                self.ui.choose.side_effect = [
                    "vpn01",
                    "details",
                    None,
                    "vpn01",
                    "details",
                    None,
                    None,
                ]
                shown = []
                with patch(
                    "vpn_manager.menu.profile_summary",
                    side_effect=lambda row, config, main, shown=shown: shown.append(
                        (row["public_ip"], config["endpoint"], config["key_name"])
                    ),
                ):
                    self.assertEqual(self.menu.run(), 0)
                self.route.assert_called_once()
                self.assertEqual(
                    [args[0][2:] for args, _ in self.admin.call_args_list],
                    [["info", "vpn01"], ["info", "vpn01"], ["inspect", "vpn01"]],
                )
                self.assertEqual(
                    shown,
                    [
                        ("192.0.2.15", original["endpoint"], original["key_name"]),
                        ("192.0.2.29", changed["endpoint"], changed["key_name"]),
                    ],
                )

    def test_uncorrelated_health_on_first_open_clears_stale_ip(self):
        changed = {**demo_profile("vpn01"), "health_config_id": "changed-config"}
        measured = {**demo_profile("vpn01"), "checked_at": "old"}
        self.admin.side_effect = [(changed, 0), ({**changed, "health": measured}, 0)]
        self.ui.choose.side_effect = ["vpn01", None]
        self.assertEqual(self.menu.run(), 0)
        row = self.menu.report["profiles"][0]
        self.assertEqual(row["state"], "unverified")
        self.assertIsNone(row["public_ip"])
        self.assertNotIn("health_config_id", row)
        self.ui.notice.assert_called_once()

    def test_busy_status_can_refresh_without_using_stale_actions(self):
        self.route.side_effect = [({"message": "Busy"}, 4), (demo_report(), 0)]
        self.ui.choose.side_effect = [":refresh", None]
        self.assertEqual(self.menu.run(), 0)
        self.assertEqual(self.route.call_count, 2)
        self.assertEqual(
            dict(self.ui.choose.call_args_list[0].args[0]), {":refresh": "Refresh", ":exit": "Exit"}
        )

    def test_failed_mutation_is_not_retried_and_refreshes_actual_state(self):
        measured = {**demo_profile("vpn02"), "state": "degraded", "checked_at": "later"}
        self.admin.side_effect = [
            (demo_profile("vpn02"), 0),
            ({"message": "Permission denied."}, 3),
            ({**demo_profile("vpn02"), "health": measured}, 0),
        ]
        self.ui.choose.side_effect = ["vpn02", "up", None, None]
        self.assertEqual(self.menu.run(), 0)
        self.route.assert_called_once()
        self.assertEqual(
            [args[0][2] for args, _ in self.admin.call_args_list], ["info", "up", "inspect"]
        )
        self.assertEqual(self.menu.report["profiles"][1]["state"], "degraded")
        self.assertEqual(self.menu.report["profiles"][1]["checked_at"], "later")
        self.assertEqual(self.ui.notice.call_count, 1)
        self.assertEqual(self.ui.notice.call_args.args[0], "Permission denied")

    def test_label_and_autostart_update_metadata_without_rechecking_health(self):
        start = {**demo_profile("vpn02"), "autostart": None, "autostart_armed": False}
        renamed = {**start, "label": "Tokyo"}
        armed = {**renamed, "autostart": "profile", "autostart_armed": True}
        report = demo_report()
        report["profiles"][1]["checked_at"] = "original"
        self.route.return_value = (report, 0)
        self.admin.side_effect = [
            (start, 0),
            ({"profile": "vpn02", "label": "Tokyo"}, 0),
            (renamed, 0),
            ({"profile": "vpn02", "autostart_armed": True}, 0),
            (armed, 0),
        ]
        self.ui.choose.side_effect = ["vpn02", "label", "autostart", None, None]
        self.ui.input.return_value = "Tokyo"
        with patch("vpn_manager.menu.datetime", wraps=datetime) as clock:
            self.assertEqual(self.menu.run(), 0)
        clock.now.assert_called_once()
        self.route.assert_called_once()
        self.assertEqual(
            self.admin.call_args_list,
            [
                call(["menu-data", "profile", "info", "vpn02"], None),
                call(["menu-data", "profile", "label", "vpn02", "--", "Tokyo"], None),
                call(["menu-data", "profile", "info", "vpn02"], None),
                call(["menu-data", "profile", "autostart", "vpn02", "on"], None),
                call(["menu-data", "profile", "info", "vpn02"], None),
            ],
        )
        self.assertEqual(report["profiles"][1]["label"], "Tokyo")
        self.assertEqual(report["profiles"][1]["checked_at"], "original")
        headings = [args[0].plain for args, _ in self.ui.draw.call_args_list]
        self.assertIn("vpn02 · Tokyo  ·  Offline", headings)
        self.assertEqual(self.notices(), ["Label saved", "Autostart enabled"])
        self.ui.notice.assert_not_called()
        self.ui.confirm.assert_not_called()

    def notices(self):
        return [
            args[-1].plain
            for args, _ in self.ui.draw.call_args_list
            if isinstance(args[-1], Text) and args[-1].style == "green"
        ]

    def test_connection_merges_one_result_and_recomputes_duplicates(self):
        report = demo_report()
        peer, row, main = report["profiles"]
        peer["checked_at"] = "peer-check"
        self.route.return_value = (report, 0)
        measured = {
            **row,
            "state": "healthy",
            "checked_at": "new-check",
            "is_connected": True,
            "desired_up": True,
            "public_ip": peer["public_ip"],
            "tunnel_unit": "active",
            "tunnel_link": "up",
            "proxy_port": 1082,
            "proxy_unit": "active",
            "proxy": "socks5://127.0.0.1:1082",
        }
        self.admin.side_effect = [
            (demo_profile("vpn02"), 0),
            (measured, 0),
            ({**demo_profile("vpn02"), "proxy_port": 1082}, 0),
        ]
        self.ui.choose.side_effect = ["vpn02", "up", None, None]
        self.assertEqual(self.menu.run(), 0)
        self.route.assert_called_once()
        self.assertEqual(
            [args[0][2] for args, _ in self.admin.call_args_list], ["info", "up", "info"]
        )
        self.assertEqual(self.menu.online_profiles(), {"vpn01", "vpn02", "vpnmain"})
        self.assertEqual(peer["duplicates"], ["vpn02"])
        self.assertEqual(row["duplicates"], ["vpn01"])
        self.assertEqual(row["proxy_unit"], "active")
        self.assertEqual(row["checked_at"], "new-check")
        self.assertEqual(peer["checked_at"], "peer-check")
        self.assertEqual(main["public_ip"], "203.0.113.21")
        self.assertEqual(self.notices(), ["Connected"])
        self.ui.confirm.assert_not_called()
        self.ui.notice.assert_not_called()

    def test_uncertain_result_and_busy_read_leave_profile_unverified(self):
        self.admin.side_effect = [
            (demo_profile("vpn02"), 0),
            ({"profile": "vpn02"}, 0),
            ({"message": "VPN busy"}, 4),
        ]
        self.ui.choose.side_effect = ["vpn02", "up", "back", None]
        self.assertEqual(self.menu.run(), 0)
        self.route.assert_called_once()
        self.assertEqual(
            [args[0][2] for args, _ in self.admin.call_args_list], ["info", "up", "inspect"]
        )
        self.assertEqual(self.menu.report["profiles"][1]["state"], "unverified")
        self.assertIsNone(self.menu.report["profiles"][1]["public_ip"])
        self.assertEqual(self.ui.notice.call_count, 1)
        self.assertEqual(self.ui.notice.call_args.args[0], "VPN busy")
        self.assertIn("The change completed", self.ui.notice.call_args.args[1].plain)
        self.assertEqual(self.ui.choose.call_args_list[2].args[0], [("back", "Back")])

    def test_proxy_add_observes_only_the_changed_profile(self):
        changed = {**demo_profile("vpn02"), "proxy_port": 1082, "proxy": "socks5://127.0.0.1:1082"}
        self.admin.side_effect = [
            (demo_profile("vpn02"), 0),
            (changed, 0),
            ({**changed, "health": {**changed, "proxy_unit": "inactive", "checked_at": "new"}}, 0),
        ]
        self.ui.choose.side_effect = ["vpn02", "proxy", None, None]
        self.ui.input.return_value = "1082"
        self.assertEqual(self.menu.run(), 0)
        self.route.assert_called_once()
        self.assertEqual(
            self.admin.call_args_list,
            [
                call(["menu-data", "profile", "info", "vpn02"], None),
                call(["menu-data", "profile", "proxy", "add", "vpn02", "1082"], None),
                call(["menu-data", "profile", "inspect", "vpn02"], None),
            ],
        )
        self.assertEqual(self.menu.report["profiles"][1]["proxy_port"], 1082)
        self.assertEqual(self.notices(), ["SOCKS5 port saved"])
        self.ui.notice.assert_not_called()

    def test_restart_and_disconnect_write_once_and_show_the_result_on_the_profile(self):
        row = demo_profile("vpn01")
        row["is_connected"] = True
        restarted = {**row, "public_ip": "192.0.2.19", "checked_at": "restart-check"}
        disconnected = {
            **restarted,
            "state": "inactive",
            "public_ip": None,
            "tunnel_link": "down",
            "tunnel_unit": "inactive",
            "proxy_unit": "inactive",
            "desired_up": False,
            "is_connected": False,
            "checked_at": "disconnect-check",
        }
        self.admin.side_effect = [(row, 0), (restarted, 0), (row, 0), (disconnected, 0), (row, 0)]
        self.ui.choose.side_effect = ["vpn01", "restart", "down", None, None]
        self.assertEqual(self.menu.run(), 0)
        self.route.assert_called_once()
        self.assertEqual(
            [args[0][2] for args, _ in self.admin.call_args_list],
            ["info", "restart", "info", "down", "info"],
        )
        self.ui.confirm.assert_not_called()
        self.ui.notice.assert_not_called()
        self.assertEqual(self.notices(), ["Restarted · previous IP 192.0.2.15", "Disconnected"])
        for args, kwargs in self.ui.choose.call_args_list[1:4]:
            self.assertEqual(kwargs["selected"], "details")
            for action in {"down", "restart"} & dict(args[0]).keys():
                self.assertIn("sessions", dict(args[0])[action])
        self.assertEqual(self.menu.report["profiles"][0]["checked_at"], "disconnect-check")

    def test_proxy_toggle_shows_impact_and_updates_only_the_profile(self):
        original = demo_profile("vpn01")
        stopped = {
            **original,
            "proxy_unit": "inactive",
            "state": "degraded",
            "reasons": ["proxy_unavailable"],
            "public_ip": None,
            "checked_at": "stopped",
        }
        started = {**original, "checked_at": "started"}
        self.admin.side_effect = [
            (original, 0),
            (stopped, 0),
            (original, 0),
            (started, 0),
            (original, 0),
        ]
        self.ui.choose.side_effect = ["vpn01", "proxy-stop", "proxy-start", None, None]
        self.assertEqual(self.menu.run(), 0)
        self.route.assert_called_once()
        self.assertEqual(
            [args[0][2:] for args, _ in self.admin.call_args_list],
            [
                ["info", "vpn01"],
                ["proxy", "stop", "vpn01"],
                ["info", "vpn01"],
                ["proxy", "start", "vpn01"],
                ["info", "vpn01"],
            ],
        )
        choices = dict(self.ui.choose.call_args_list[1].args[0])
        self.assertIn("Active · 1081", choices["proxy-stop"])
        self.assertIn("sessions may close", self.ui.confirm.call_args.args[-1])
        self.assertIn("proxy-start", dict(self.ui.choose.call_args_list[2].args[0]))
        self.assertEqual(self.notices(), ["Proxy stopped", "Proxy started"])
        self.ui.confirm.assert_called_once()
        self.ui.notice.assert_not_called()

    def test_unarmed_autostart_offers_both_choices_and_defaults_to_back(self):
        unarmed = {**demo_profile("vpn02"), "autostart_armed": False}
        disabled = {**unarmed, "autostart": None}
        self.admin.side_effect = [(unarmed, 0), (disabled, 0), (disabled, 0)]
        self.ui.choose.side_effect = ["vpn02", "autostart", "back", "autostart", "off", None, None]
        self.assertEqual(self.menu.run(), 0)
        self.assertEqual(
            self.admin.call_args_list,
            [
                call(["menu-data", "profile", "info", "vpn02"], None),
                call(["menu-data", "profile", "autostart", "vpn02", "off"], None),
                call(["menu-data", "profile", "info", "vpn02"], None),
            ],
        )
        args, kwargs = self.ui.choose.call_args_list[2]
        self.assertEqual(
            dict(args[0]), {"on": "Enable autostart", "off": "Disable autostart", "back": "Back"}
        )
        self.assertEqual(kwargs["selected"], "back")
        self.assertEqual(self.notices(), ["Autostart disabled"])
        self.ui.notice.assert_not_called()

    def test_main_recover_and_delete_keep_explicit_confirmation(self):
        pending = {**demo_profile("vpn01"), "replacement_pending": True}
        main = demo_report()["main_vpn"]
        change = Mock()
        self.ui.confirm.return_value = False
        connection(self.ui, change, pending, None, "recover")
        for action in ("down", "up", "restart"):
            connection(self.ui, change, demo_profile("vpnmain"), main, action)
        delete_profile(self.ui, change, demo_profile("vpn02"))
        change.assert_not_called()
        self.assertEqual(
            [args[1] for args, _ in self.ui.confirm.call_args_list],
            ["Recover profile", "Disconnect", "Connect", "Restart", "Delete profile"],
        )

        self.ui.confirm.return_value = True
        change.return_value = {"state": "inactive", "reasons": ["tunnel_inactive"]}
        result = connection(self.ui, change, pending, None, "recover")
        change.assert_called_once_with("menu-data", "profile", "recover", "vpn01")
        self.assertEqual(result, "Offline · tunnel inactive")

    def test_connection_warning_keeps_the_result_report(self):
        change = Mock(return_value={"state": "unknown", "reasons": ["dns_failed"]})
        self.assertEqual(
            connection(self.ui, change, demo_profile("vpn02"), None, "up"), "Unknown · dns failed"
        )

    def test_main_preview_displays_kill_switch_and_original_ip_warning(self):
        self.menu.report = {"profiles": [{"profile": "vpnmain", "proxy_port": None}]}
        self.ui.choose.return_value = "vpnmain"
        warning = "If the main VPN fails, internet traffic can use your original public IP."
        self.route.return_value = (
            {
                "impact": {"host": "Main tunnel, default network if the tunnel fails"},
                "kill_switch": "off",
                "warning": warning,
                "reasons": [],
            },
            0,
        )
        with patch("vpn_manager.menu.fields", side_effect=lambda values: values):
            self.menu.preview_main()
        self.assertEqual(self.route.call_args.args[1], ["main", "vpnmain", "--dry-run"])
        title, fields, shown_warning, _ = self.ui.page.call_args.args
        self.assertEqual(title, "MAIN VPN PREVIEW · vpnmain")
        self.assertEqual(fields["Kill Switch"], "Off")
        self.assertEqual(shown_warning, warning)

    def test_main_controls_show_disconnect_during_outage_and_confirm_kill_switch(self):
        row = demo_profile("vpnmain")
        main = {**demo_report()["main_vpn"], "link_up": False, "connection": "down"}
        self.menu.profile_choice(row, row, main, "", None)
        choices = dict(self.ui.choose.call_args.args[0])
        self.assertEqual(choices["down"], "Disconnect · use original IP")
        self.assertIn("up", choices)
        self.assertIn("location", choices)
        self.assertIn("key", choices)
        self.assertEqual(self.ui.choose.call_args.kwargs["selected"], "details")
        with patch.object(self.menu, "change") as change:
            self.ui.confirm.return_value = False
            self.menu.profile_action("kill-switch", row, row, main)
            change.assert_not_called()
            self.assertIn("original public IP", self.ui.confirm.call_args.args[-1])
            self.ui.confirm.return_value = True
            self.menu.profile_action("kill-switch", row, row, main)
            change.assert_called_once_with(
                "menu-data", "main", "kill-switch", "vpnmain", "off", "--allow-direct"
            )

    def test_disconnect_with_proxy_still_active_keeps_the_result_report(self):
        row = demo_profile("vpn01")
        change = Mock(return_value={**row, "state": "inactive", "desired_up": False})
        result = connection(self.ui, change, row, None, "down")
        change.assert_called_once_with("menu-data", "profile", "down", "vpn01")
        self.assertEqual(result, "Offline · Proxy active")

    def test_reopen_reconciles_external_port_change_and_refresh_reads_all_state(self):
        changed = {
            **demo_profile("vpn02"),
            "proxy_port": 1090,
            "label": "New label",
            "health_config_id": "changed-config",
        }
        refreshed = demo_report()
        refreshed["profiles"][0].update(state="inactive", public_ip=None)
        self.route.side_effect = [(demo_report(), 0), (refreshed, 0)]
        self.admin.side_effect = [
            (demo_profile("vpn02"), 0),
            (changed, 0),
            ({**changed, "health": {**changed, "proxy_unit": "inactive", "checked_at": "new"}}, 0),
        ]
        self.ui.choose.side_effect = ["vpn02", None, "vpn02", None, ":refresh", None]
        self.assertEqual(self.menu.run(), 0)
        self.assertEqual(
            [args[0][2] for args, _ in self.admin.call_args_list], ["info", "info", "inspect"]
        )
        self.assertEqual(
            [args[1] for args, _ in self.route.call_args_list], [["status"], ["status"]]
        )
        self.assertIs(self.menu.report, refreshed)
        self.assertEqual(self.menu.report["profiles"][0]["state"], "inactive")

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
        self.assertEqual(profile_actions(offline), [("recover", "Recover profile")])

    def test_profile_details_keep_measured_proxy_gate_and_schedule(self):
        row = demo_profile("vpn01")
        row.update(state="blocked", reasons=["proxy_unavailable"])
        row["auto_resolve_duplicate_ip"].update(
            enabled=True,
            status="blocked",
            reason="proxy_unavailable",
            attempts=4,
            duplicates=["vpn02"],
        )
        info = demo_profile("vpn01")
        info["auto_resolve_duplicate_ip"].update(enabled=True, status="online")
        info["scheduled_reconnect"]["interval_seconds"] = 1800
        self.admin.side_effect = [(info, 0)]
        config = self.menu._profile_info(row, None)
        self.menu.profile_choice(row, config, None, "", None)
        choices = dict(self.ui.choose.call_args.args[0])
        self.assertIn("Blocked", choices["details"])
        self.assertIn("On · Blocked", choices["duplicate-ip"])
        self.assertIn("30m", choices["schedule"])
        self.assertEqual(config["auto_resolve_duplicate_ip"]["attempts"], 4)
        self.assertEqual(config["auto_resolve_duplicate_ip"]["duplicates"], ["vpn02"])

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

    def test_offline_replacements_use_one_apply_and_only_refresh_the_profile(self):
        for kind in ("key", "location"):
            with self.subTest(kind=kind):
                self.setUp()
                previous = demo_profile("vpn02")
                changed = {**previous, "label": "New label", "health_config_id": "new-config"}
                before = {**previous, "client_public_key": "old-id"}
                after = {**changed, "client_public_key": "new-id"}
                preview = {
                    "changed": True,
                    "reconnect": False,
                    "before": before,
                    "after": after,
                    "confirmation": "0123456789abcdef",
                }
                key = {"name": "new", "public_key": "new-id"}
                self.admin.side_effect = [
                    (previous, 0),
                    ({**changed, "health": {**changed, "checked_at": "new"}}, 0),
                ]
                self.route.side_effect = [
                    (demo_report(), 0),
                    (preview, 0),
                    ({"reconnect": False}, 0),
                ]
                self.ui.choose.side_effect = ["vpn02", kind, "apply", None, None]
                self.ui.input.return_value = "New label"
                with (
                    patch("vpn_manager.menu_profile.choose_key", return_value=key),
                    patch("vpn_manager.menu_profile.ConfigFilePicker") as picker,
                ):
                    picker.return_value.choose.return_value = Path("new.conf")
                    self.assertEqual(self.menu.run(), 0)
                args = (
                    ["change-key", "vpn02", "new"]
                    if kind == "key"
                    else ["change-location", "vpn02", "new.conf", "--label=New label"]
                )
                self.assertEqual(
                    [call.args[1] for call in self.route.call_args_list],
                    [
                        ["status"],
                        [*args, "--dry-run"],
                        [*args, "--apply", "--confirm=0123456789abcdef"],
                    ],
                )
                self.assertEqual(
                    [args[0][2:] for args, _ in self.admin.call_args_list],
                    [["info", "vpn02"], ["inspect", "vpn02"]],
                )
                self.assertIn("Configuration saved", self.notices())
                self.assertEqual(self.menu.report["profiles"][1]["state"], "inactive")
                self.ui.confirm.assert_not_called()
                self.ui.notice.assert_not_called()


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
            patch("vpn_manager.linux.gum.shutil.which", return_value=None) as which,
            patch("vpn_manager.linux.gum.os.path.lexists", return_value=False),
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
                self.assertEqual(which.call_count, 2)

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

    def test_admin_never_switches_disconnect_and_recovery_intent(self):
        store = Mock()
        for action, pending in (("down", True), ("recover", False)):
            with self.subTest(action=action):
                options = admin._menu_arguments(["menu-data", "profile", action, "vpn01"])
                store.get.return_value = SimpleNamespace(name="vpn01", replacement_pending=pending)
                self.assertEqual(options.command, "down")
                with (
                    patch.object(admin.main_vpn, "current", return_value=None),
                    patch.object(admin.automatic, "pause") as pause,
                    patch.object(connections, "stop") as stop,
                    patch.object(connections, "recover_replacement") as recover,
                    self.assertRaisesRegex(BusyError, "recovery state changed"),
                ):
                    admin._change(options.command, options, store, b"")
                pause.assert_not_called()
                stop.assert_not_called()
                recover.assert_not_called()
        with self.assertRaises(InputError):
            admin._menu_arguments(["menu-data", "main", "recover", "vpn01"])

    def test_menu_inspect_measures_one_profile_after_role_validation(self):
        profile = Profile(
            "vpn01", parse_wireguard(wireguard_fixture(endpoint="wg.example.org:51820"))
        )
        store = Mock()
        store.get.return_value = profile
        options = admin._menu_arguments(["menu-data", "profile", "inspect", "vpn01"])
        self.assertEqual(options.command, "info")
        with (
            patch.object(admin.main_vpn, "current") as main,
            patch.object(admin.config, "profile_confirmation_key", return_value=b"fixture"),
            patch.object(admin.automatic, "configure", return_value={"reconnect": "idle"}),
            patch.object(admin.health, "measure", return_value={"profile": "vpn01"}) as measure,
            patch.object(admin.health, "measure_all") as measure_all,
        ):
            main.return_value = SimpleNamespace(profile="vpn01")
            with self.assertRaisesRegex(BusyError, "assignment changed"):
                admin._read_action(options.command, options, store)
            measure.assert_not_called()
            main.return_value = None
            result, code = admin._read_action(options.command, options, store)
        self.assertEqual(code, 0)
        self.assertTrue(result["health_config_id"])
        self.assertIn("interval_seconds", result["scheduled_reconnect"])
        self.assertEqual(
            result["health"], {"profile": "vpn01", "health_config_id": result["health_config_id"]}
        )
        self.assertEqual(result["endpoint"], "wg.example.org:51820")
        measure.assert_called_once_with(profile)
        measure_all.assert_not_called()
        store.list.assert_not_called()
        with self.assertRaises(InputError):
            admin._menu_arguments(["menu-data", "main", "inspect", "vpn01"])

    def test_config_identity_matches_across_menu_reads_only_for_same_settings(self):
        profile = Profile("vpn01", parse_wireguard(wireguard_fixture()), port=1081)
        store = Mock()
        store.list.return_value = [profile]
        status = admin._menu_arguments(["menu-data", "report", "status"])
        info = admin._menu_arguments(["menu-data", "profile", "info", "vpn01"])
        down = admin._menu_arguments(["menu-data", "profile", "down", "vpn01"])
        public_status = admin.parse_arguments(["status", "--json"])
        observed = demo_report()["profiles"][0]
        del observed["health_config_id"]
        with (
            patch.object(admin.main_vpn, "current", return_value=None),
            patch.object(admin.main_vpn, "status", return_value=None),
            patch.object(admin.recovery, "observation", side_effect=contextlib.nullcontext),
            patch.object(admin.config, "profile_confirmation_key", return_value=b"fixture"),
            patch.object(admin.automatic, "configure", return_value={}),
            patch.object(admin.automatic, "pause"),
            patch.object(connections, "stop"),
            patch.object(admin.health, "measure_all", side_effect=lambda _: [observed.copy()]),
            patch.object(admin.health, "measure", side_effect=lambda profile: profile.public()),
        ):
            report, _ = admin._read_action("status", status, store)
            identity = report["profiles"][0]["health_config_id"]
            self.assertTrue(identity)
            store.get.return_value = replace(profile, label="Renamed")
            metadata, _ = admin._read_action("info", info, store)
            self.assertEqual(metadata["health_config_id"], identity)
            self.assertNotIn(profile.wireguard.private_key, str(metadata))
            self.assertEqual(admin._change("down", down, store, b"")["health_config_id"], identity)
            public_report, _ = admin._read_action("status", public_status, store)
            self.assertNotIn("health_config_id", public_report["profiles"][0])
            for settings in (
                replace(profile.wireguard, endpoint_host="new.example.org"),
                parse_wireguard(wireguard_fixture(2)),
            ):
                store.get.return_value = replace(profile, wireguard=settings)
                metadata, _ = admin._read_action("info", info, store)
                self.assertNotEqual(metadata["health_config_id"], identity)
                self.assertNotIn(settings.private_key, str(metadata))

    def test_literal_label_preserves_display_flag_like_text(self):
        options = admin._menu_arguments(["menu-data", "profile", "label", "vpn01", "--", "--json"])
        self.assertEqual(options.label, "--json")
        self.assertFalse(options.json)
