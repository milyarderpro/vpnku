import contextlib
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from test_menu import demo_report
from test_profiles import wireguard_fixture

from vpn_manager.errors import BusyError, InputError
from vpn_manager.menu import Menu
from vpn_manager.menu_diagnostics import diagnostics
from vpn_manager.menu_exclude import exclusions
from vpn_manager.menu_import import import_profile
from vpn_manager.menu_keys import add_key, private_keys, read_new_key, select_key
from vpn_manager.menu_terminal import Terminal
from vpn_manager.wg_config import parse_wireguard

KEY = {"name": "Back", "public_key": "a" * 43 + "=", "profiles": []}


class MenuStage7BTests(unittest.TestCase):
    def setUp(self):
        self.ui = Mock(spec=Terminal)
        self.ui.console = SimpleNamespace(width=80, height=24, print=Mock())
        self.ui.progress.side_effect = lambda _: contextlib.nullcontext()
        self.ui.countdown.side_effect = lambda _: contextlib.nullcontext()
        self.change = Mock()
        self.data = wireguard_fixture(endpoint="demo.example:51820")
        self.secret = parse_wireguard(self.data).private_key
        self.read_config = Mock(return_value=self.data)
        picker = self.enterContext(patch("vpn_manager.menu_import.ConfigFilePicker"))
        self.choose_file = picker.return_value.choose
        self.choose_file.return_value = Path("/other/sg-sng.conf")
        self.key = KEY
        self.preview = {
            "profile": "vpn02",
            "label": "sg sng",
            "proxy_port": 1082,
            "key_name": KEY["name"],
            "client_public_key": KEY["public_key"],
            "endpoint": "demo.example:51820",
        }
        self.request = Mock(side_effect=self.reply)

    def reply(self, *args, **kwargs):
        if args[0] == "list":
            return {"profiles": [{"profile": "vpn01", "proxy_port": 1081}]}
        if args[:2] == ("keys", "list"):
            return {"keys": [self.key]}
        if args[:2] == ("keys", "add"):
            self.key = {**KEY, "name": args[-1]}
            return {"key": self.key, "created": True}
        if args[:2] == ("menu-data", "key-preview"):
            return {"key": self.key, "created": args[-1] == "test-key"}
        if args[:3] == ("menu-data", "key-manage", KEY["public_key"]):
            if args[4] == "rename":
                self.key = {**KEY, "name": args[-1]}
            return {"key": self.key}
        flags = dict(arg.removeprefix("--").split("=", 1) for arg in args[5:])
        return {
            **self.preview,
            "profile": args[4],
            "label": flags["label"],
            "proxy_port": int(flags["port"]) if "port" in flags else None,
            "key_name": flags.get("key", flags.get("new-key", self.key["name"])),
        }

    def import_file(self):
        import_profile(self.ui, self.request, self.change, self.read_config, set())

    def test_file_key_is_automatic_and_edit_retains_values(self):
        self.ui.choose.side_effect = ["label", "port", "save"]
        self.ui.input.side_effect = ["Singapore", ""]
        self.change.return_value = {"profile": "vpn02"}
        self.import_file()
        self.read_config.assert_called_once_with("/other/sg-sng.conf")
        self.ui.secret.assert_not_called()
        headings = [args[0].plain for args, _ in self.ui.draw.call_args_list]
        self.assertEqual(headings[0], "REVIEW & SAVE")
        self.assertNotIn("PROFILE SETTINGS", headings)
        self.assertEqual(
            dict(self.ui.choose.call_args_list[0].args[0]),
            {
                "cancel": "Cancel",
                "name": "Profile ID  ·  vpn02",
                "label": "Label  ·  sg sng",
                "port": "SOCKS5  ·  socks5://127.0.0.1:1082",
                "save": "Save",
                "connect": "Save & Connect",
            },
        )
        self.assertEqual(self.ui.choose.call_args_list[0].kwargs["selected"], "cancel")
        self.assertEqual(self.ui.choose.call_args_list[2].kwargs["selected"], "port")
        self.assertEqual(self.ui.choose.call_args_list[1].kwargs["selected"], "label")
        self.change.assert_called_once_with(
            "menu-data",
            "import-save",
            KEY["public_key"],
            "Back",
            "import",
            "-",
            "vpn02",
            "--label=Singapore",
            data=self.data,
        )
        self.ui.notice.assert_called_once_with("Profile saved", "vpn02")
        self.assertNotIn(self.secret, str(self.ui.mock_calls))

    def test_invalid_file_rejected_before_key_prompt(self):
        self.read_config.return_value = self.data.replace(b"51820", b"99999")
        self.choose_file.side_effect = [Path("/other/sg-sng.conf"), None]
        self.import_file()
        self.assertEqual(self.choose_file.call_count, 2)
        self.ui.notice.assert_called_once()
        self.request.assert_not_called()
        self.ui.secret.assert_not_called()
        self.change.assert_not_called()

    def test_cancel_after_new_key_only_previews(self):
        self.ui.choose.side_effect = [":add", "cancel"]
        self.ui.input.return_value = "test-key"
        self.ui.secret.return_value = self.secret
        placeholder = self.data.replace(self.secret.encode(), b"<insert_your_private_key_here>")
        self.read_config.return_value = placeholder
        self.import_file()
        self.request.assert_called_with(
            "menu-data",
            "import-preview",
            "import",
            "-",
            "vpn02",
            "--label=sg sng",
            "--port=1082",
            "--new-key=test-key",
            data=self.secret.encode() + b"\n" + placeholder,
        )
        self.change.assert_not_called()
        self.assertNotIn(self.secret, str(self.ui.draw.call_args_list))

    def test_save_and_connect_failure_keeps_successful_save_visible(self):
        self.ui.choose.side_effect = ["connect"]
        self.change.side_effect = [
            {"profile": "vpn02"},
            BusyError("Private key is in use by vpn01."),
        ]
        self.import_file()
        self.change.assert_called_with("menu-data", "profile", "up", "vpn02")
        self.assertEqual(self.change.call_count, 2)
        self.assertEqual(self.ui.notice.call_args.args[0], "Profile saved · connection failed")
        self.assertIn("vpn01", self.ui.notice.call_args.args[-1])

    def test_save_and_connect_displays_the_verified_connection(self):
        self.ui.choose.return_value = "connect"
        self.change.side_effect = [
            {"profile": "vpn02"},
            {
                "state": "healthy",
                "public_ip": "192.0.2.20",
                "dns_check": "passed",
                "proxy_dns_check": "passed",
                "proxy": "socks5://127.0.0.1:1082",
                "proxy_port": 1082,
            },
        ]
        with patch("vpn_manager.menu_import.fields", side_effect=lambda values: values):
            self.import_file()
        self.assertEqual(self.change.call_count, 2)
        self.change.assert_called_with("menu-data", "profile", "up", "vpn02")
        self.ui.notice.assert_called_once_with(
            "Profile saved · Online",
            "vpn02",
            {"Public IP": "192.0.2.20", "DNS": "OK", "SOCKS5": "socks5://127.0.0.1:1082"},
            "",
        )

    def test_save_and_connect_shows_unverified_without_retrying_import(self):
        self.ui.choose.return_value = "connect"
        self.change.side_effect = [
            {"profile": "vpn02"},
            {"state": "unknown", "reasons": ["dns_failed"], "proxy": "socks5://127.0.0.1:1082"},
        ]
        self.import_file()
        self.assertEqual(self.change.call_count, 2)
        self.assertEqual(self.ui.notice.call_args.args[0], "Profile saved · connection unverified")
        self.assertEqual(self.ui.notice.call_args.args[-1], "dns failed")

    def test_import_duplicate_offers_existing_reference_without_sending_secret_again(self):
        self.ui.choose.side_effect = [":add", "save"]
        self.ui.input.return_value = "duplicate"
        self.ui.secret.return_value = self.secret
        self.ui.confirm.return_value = True
        missing = self.data.replace(self.secret.encode(), b"")
        self.read_config.return_value = missing
        self.change.return_value = {"profile": "vpn02"}
        self.import_file()
        self.ui.confirm.assert_called_once_with(
            "Private key already saved", "Use existing key", "Back"
        )
        self.assertEqual(self.change.call_args.args[-1], "--key=Back")
        self.assertEqual(self.change.call_args.kwargs["data"], missing)

    def test_saved_key_selection_cannot_silently_change_identity(self):
        self.read_config.return_value = self.data.replace(self.secret.encode(), b"")
        self.ui.choose.side_effect = [KEY["public_key"]]
        self.preview["client_public_key"] = "different"
        with self.assertRaises(BusyError):
            self.import_file()
        self.change.assert_not_called()

    def test_back_key_and_back_navigation_are_distinct_in_gum_options(self):
        terminal = Terminal("unused", no_color=True)
        with (
            patch.object(terminal, "draw"),
            patch.object(terminal.console, "print"),
            patch.object(terminal, "_widget") as widget,
        ):

            def choose(args, **kwargs):
                self.assertEqual(len(args), len(set(args)))
                return next(label for label in args if label.startswith("Back  ·"))

            widget.side_effect = choose
            self.assertEqual(
                select_key(terminal, self.request, set(), heading="KEYS"), ("saved", KEY)
            )
            widget.side_effect = None
            widget.return_value = "Back"
            self.assertEqual(
                select_key(terminal, self.request, set(), heading="KEYS"), ("back", None)
            )

    def test_duplicate_key_can_use_existing_without_write(self):
        self.ui.input.return_value = "duplicate"
        self.ui.secret.return_value = self.secret
        self.ui.confirm.return_value = True
        self.assertEqual(add_key(self.ui, self.request), KEY)
        self.request.assert_called_once_with(
            "menu-data",
            "key-preview",
            "keys",
            "add",
            "duplicate",
            data=self.secret.encode() + b"\n",
        )
        self.assertEqual(self.ui.confirm.call_args.args[1], "Use existing key")

    def test_rename_reopens_same_detail_and_list_focus_uses_public_identity(self):
        self.ui.choose.side_effect = [KEY["public_key"], "rename", None, None]
        self.ui.input.return_value = "NewName"
        private_keys(self.ui, self.request, set())
        self.assertIn(
            call("menu-data", "key-manage", KEY["public_key"], "keys", "rename", "Back", "NewName"),
            self.request.call_args_list,
        )
        self.assertEqual(self.ui.draw.call_args_list[2].args[0].plain, "PRIVATE KEY · NewName")
        self.assertEqual(self.ui.choose.call_args_list[2].kwargs["selected"], "rename")
        self.assertEqual(self.ui.choose.call_args_list[3].kwargs["selected"], KEY["public_key"])

    def test_delete_is_confirmed_and_keys_with_references_have_no_delete_option(self):
        self.key = {**KEY, "profiles": ["vpn01"]}
        self.ui.choose.side_effect = [KEY["public_key"], None, None]
        private_keys(self.ui, self.request, set())
        self.assertNotIn("delete", dict(self.ui.choose.call_args_list[1].args[0]))
        self.ui.confirm.assert_not_called()

        self.key = KEY
        self.ui.choose.side_effect = [KEY["public_key"], "delete", "delete", None]
        self.ui.confirm.side_effect = [False, True]
        private_keys(self.ui, self.request, set())
        delete = call("menu-data", "key-manage", KEY["public_key"], "keys", "delete", "Back")
        self.assertEqual(self.request.call_args_list.count(delete), 1)
        self.assertEqual(self.ui.confirm.call_count, 2)
        self.assertEqual(self.ui.choose.call_args.kwargs["selected"], ":add")

    def test_add_from_key_list_returns_to_new_key_without_full_dashboard_refresh(self):
        self.ui.choose.side_effect = [":keys", ":add", None, None]
        self.ui.input.return_value = "test-key"
        self.ui.secret.return_value = self.secret
        self.ui.confirm.return_value = True
        route = Mock(
            side_effect=lambda options, args: (
                (demo_report(), 0) if args == ["status"] else (self.reply(*args), 0)
            )
        )
        admin = Mock(side_effect=lambda args, data: (self.reply(*args, data=data), 0))
        menu = Menu(self.ui, route, admin, self.read_config)
        self.assertEqual(menu.run(), 0)
        self.assertEqual([args[1] for args, _ in route.call_args_list].count(["status"]), 1)
        self.assertEqual(self.ui.choose.call_args_list[2].kwargs["selected"], KEY["public_key"])
        self.assertEqual(self.ui.choose.call_args.kwargs["selected"], ":keys")

    def test_escape_from_hidden_key_input_keeps_the_name_in_the_previous_field(self):
        self.ui.input.side_effect = ["test-key", None]
        self.ui.secret.return_value = None
        self.assertIsNone(read_new_key(self.ui))
        self.assertEqual(
            self.ui.input.call_args_list,
            [
                call("New private key name", value=""),
                call("New private key name", value="test-key"),
            ],
        )
        self.ui.secret.assert_called_once()

    def test_import_renames_in_place_then_keeps_the_selected_file(self):
        self.read_config.return_value = self.data.replace(self.secret.encode(), b"")
        self.ui.choose.side_effect = [":rename", KEY["public_key"], KEY["public_key"], "save"]
        self.ui.input.return_value = "Renamed"
        self.change.return_value = {"profile": "vpn02"}
        self.import_file()
        self.read_config.assert_called_once()
        self.assertIn(
            call("menu-data", "key-manage", KEY["public_key"], "keys", "rename", "Back", "Renamed"),
            self.request.call_args_list,
        )
        self.assertEqual(self.ui.choose.call_args_list[2].kwargs["selected"], KEY["public_key"])
        self.change.assert_called_once()
        self.assertEqual(self.change.call_args.args[-1], "--key=Renamed")

    def test_new_key_is_sent_only_for_preview_and_the_single_import_save(self):
        missing = self.data.replace(self.secret.encode(), b"")
        self.read_config.return_value = missing
        self.ui.choose.side_effect = [":add", "save"]
        self.ui.input.return_value = "test-key"
        self.ui.secret.return_value = self.secret
        self.change.return_value = {"profile": "vpn02"}
        self.import_file()
        self.change.assert_called_once()
        args, kwargs = self.change.call_args
        self.assertEqual(args[:4], ("menu-data", "import-save", KEY["public_key"], "test-key"))
        self.assertEqual(args[-1], "--new-key=test-key")
        self.assertEqual(kwargs["data"], self.secret.encode() + b"\n" + missing)
        self.assertNotIn(self.secret, str(self.ui.mock_calls))
        self.assertNotIn(self.secret, str(args))

    def test_preview_conflict_disables_saving_until_settings_are_corrected(self):
        def reply(*args, **kwargs):
            if args[:2] == ("menu-data", "import-preview") and "--port=1082" in args:
                raise InputError("Port is already in use.")
            return self.reply(*args, **kwargs)

        self.request.side_effect = reply
        self.ui.choose.side_effect = ["port", "save"]
        self.ui.input.return_value = "1083"
        self.change.return_value = {"profile": "vpn02"}
        self.import_file()
        self.assertEqual(self.ui.draw.call_args_list[0].args[-1].plain, "Port is already in use.")
        self.assertNotIn("save", dict(self.ui.choose.call_args_list[0].args[0]))
        self.change.assert_called_once()
        self.assertIn("--port=1083", self.change.call_args.args)

    def test_save_conflict_only_retries_after_a_new_choice(self):
        self.ui.choose.side_effect = ["save", "cancel"]
        self.change.side_effect = InputError("Port is already in use.")
        self.import_file()
        self.change.assert_called_once()
        self.ui.notice.assert_called_once()
        self.assertEqual(self.ui.choose.call_args.kwargs["selected"], "cancel")

    def test_escape_from_review_keeps_key_and_file_positions(self):
        self.read_config.return_value = self.data.replace(self.secret.encode(), b"")
        self.choose_file.side_effect = [Path("/other/sg-sng.conf"), None]
        self.ui.choose.side_effect = [KEY["public_key"], None, None]
        self.import_file()
        self.assertEqual(self.ui.choose.call_args.kwargs["selected"], KEY["public_key"])
        self.assertEqual(self.choose_file.call_count, 2)
        self.read_config.assert_called_once()
        self.change.assert_not_called()

    def test_exclude_search_shows_unavailable_app_without_mutation(self):
        self.request.side_effect = [
            {
                "applications": [
                    {"id": "demo.desktop", "name": "Demo", "unavailable": "Unsupported"}
                ]
            },
            {"exclusions": [], "warning": "Direct uses your real public IP."},
            {"exclusions": [], "warning": "Direct uses your real public IP."},
        ]
        self.ui.choose.side_effect = [":app", "demo.desktop", ":back"]
        exclusions(self.ui, self.request, self.change)
        self.change.assert_not_called()
        self.assertTrue(self.ui.choose.call_args_list[1].kwargs["search"])
        self.ui.notice.assert_called_once_with("Application unavailable", "Unsupported")

    def test_exclude_mutations_and_pending_decisions(self):
        for decision, command in (("save", "confirm"), ("restore", "rollback"), (None, None)):
            with self.subTest(decision=decision):
                self.request.reset_mock()
                report = {"exclusions": [], "warning": "Direct uses your real public IP."}
                deadline = time.monotonic_ns() + 6_000_000_000
                transaction = "ab" * 16
                responses = [{"applications": []}, report]
                if command:
                    responses.append(
                        {
                            "transaction_state": "confirmed"
                            if command == "confirm"
                            else "rolled_back"
                        }
                    )
                self.request.side_effect = [*responses, report]
                self.change.return_value = {
                    "transaction_state": "pending",
                    "deadline_ns": deadline,
                    "transaction_id": transaction,
                }
                self.ui.choose.side_effect = [":subnet", decision, ":back"]
                self.ui.confirm.return_value = True
                self.ui.input.return_value = "198.51.100.0/24"
                exclusions(self.ui, self.request, self.change)
                self.change.assert_called_with("exclude", "add", "subnet", "198.51.100.0/24")
                self.ui.countdown.assert_called_with(deadline)
                self.assertLessEqual(
                    self.ui.choose.call_args_list[-2].kwargs["timeout_seconds"],
                    6,
                )
                calls = [call.args for call in self.request.call_args_list]
                self.assertEqual(calls[2:-1], [(command, transaction)] if command else [])

    def test_direct_preview_escape_keeps_target_and_delete_selects_neighbor(self):
        rows = [
            {"id": i, "type": "ip", "target": f"192.0.2.{i}", "enabled": True} for i in range(1, 4)
        ]
        report = {"exclusions": rows, "warning": "Direct uses your real public IP."}
        self.request.side_effect = [
            {"applications": []},
            report,
            report,
            {**report, "exclusions": rows[::2]},
        ]
        self.ui.choose.side_effect = [":ip", "2", "remove", ":back"]
        self.ui.input.side_effect = ["192.0.2.9", None]
        self.ui.confirm.side_effect = [None, True]
        self.change.return_value = {}
        exclusions(self.ui, self.request, self.change)
        self.assertEqual(self.ui.input.call_args.kwargs["value"], "192.0.2.9")
        self.change.assert_called_once_with("exclude", "remove", "2")
        self.assertEqual(self.ui.choose.call_args.kwargs["selected"], "3")

    def test_exclude_rejects_overlap_and_cancels_disable(self):
        rule = {"id": 1, "type": "ip", "target": "198.51.100.7", "enabled": True}
        report = {"exclusions": [rule], "warning": "Direct uses your real public IP."}
        self.request.side_effect = [{"applications": []}, report, report]
        self.ui.choose.side_effect = [":subnet", ":back"]
        self.ui.input.return_value = "198.51.100.0/24"
        exclusions(self.ui, self.request, self.change)
        self.assertIn("overlap", self.ui.notice.call_args.args[-1].plain)
        self.request.side_effect = [{"applications": []}, report, report]
        self.ui.choose.side_effect = ["1", "disable", ":back"]
        self.ui.confirm.return_value = False
        exclusions(self.ui, self.request, self.change)
        self.change.assert_not_called()

    def test_diagnostics_renders_actionable_failures_without_raising(self):
        report = demo_report()
        report["duplicate_check"] = {
            "state": "unverified",
            "active_profiles": ["vpn01", "vpnmain"],
            "unverified_profiles": ["vpn01"],
            "duplicate_profiles": [],
        }
        report["profiles"][0].update(public_ip=None, duplicates=[])
        report["profiles"][2].update(duplicates=[])
        report["host_ip_check"] = {"state": "mismatch", "public_ip": "198.51.100.15"}
        route = Mock(return_value=(report, 1))
        menu = Menu(self.ui, route, Mock(), Mock())
        self.ui.choose.side_effect = ["health", "public", "duplicate", "back"]
        diagnostics(self.ui, menu.request, report, menu._profile_info)
        self.assertEqual(
            [call.args[0] for call in self.ui.result.call_args_list],
            ["VPN HEALTH", "PUBLIC IP", "DUPLICATE IPS"],
        )
        self.assertIn("Unverified", str(self.ui.result.call_args.args))
        self.assertNotIn("vpn02", str(self.ui.result.call_args.args))
        route.return_value = ({"message": "VPN busy."}, 4)
        with self.assertRaises(BusyError):
            menu.request("check", "--duplicates", result_key="duplicate_check")

    def test_diagnostics_dependencies_proxy_list_and_log_refresh(self):
        dashboard = demo_report()
        profile_info = Mock(return_value={"reconnect_attempts": 0})
        self.request.side_effect = [
            {
                "missing_packages": ["wireguard-tools"],
                "os": "Ubuntu 24.04",
                "wireguard": "unknown",
                "network_namespace": "detected",
                "docker": "inactive",
                "tailscale": "active",
                "dns": "local_resolver",
                "hints": ["Check WireGuard."],
            },
            {"profiles": [dashboard["profiles"][0]]},
            {"entries": []},
            {"entries": []},
        ]
        self.ui.choose.side_effect = [
            "dependencies",
            "proxy",
            "logs",
            "vpnmain",
            "refresh",
            "details",
            "back",
            ":back",
            "back",
        ]
        diagnostics(self.ui, self.request, dashboard, profile_info)
        self.assertEqual(
            [call.args[0] for call in self.ui.result.call_args_list],
            ["DEPENDENCIES", "PROXY LIST"],
        )
        self.assertEqual(self.ui.page.call_args.args[0], "DETAILS · vpnmain")
        profile_info.assert_called_once_with(dashboard["profiles"][2], dashboard["main_vpn"])
        self.assertIn(
            "Install missing packages with sudo apt install wireguard-tools",
            self.ui.result.call_args_list[0].args,
        )
        self.assertEqual(
            self.request.call_args_list[-2].args, ("menu-data", "main", "logs", "vpnmain")
        )
        self.assertEqual(
            self.request.call_args_list[-1].args, ("menu-data", "main", "logs", "vpnmain")
        )
