import base64
import contextlib
import io
import json
import stat
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager import admin, cli, config
from vpn_manager.arguments import parse_arguments
from vpn_manager.errors import BusyError, VpnError
from vpn_manager.services import automatic, connections, main_vpn
from vpn_manager.services.profiles import ProfileStore
from vpn_manager.wg_config import parse_wireguard


class PrivateKeyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        directory = self.root / "profiles"
        directory.mkdir(mode=0o700)
        self.store = ProfileStore(directory)
        self.enterContext(
            patch.multiple(
                config,
                PROFILES_DIR=directory,
                STATE_DIR=self.root,
                RUNTIME_DIR=self.root,
                LOCK_FILE=self.root / "changes.lock",
            )
        )
        self.data = wireguard_fixture()
        self.secret = parse_wireguard(self.data).private_key
        self.placeholder = self.data.replace(
            self.secret.encode(), b"<insert_your_private_key_here>"
        )
        self.empty = self.data.replace(self.secret.encode(), b"")
        self.missing = (
            b"\n".join(
                line for line in self.data.splitlines() if not line.startswith(b"PrivateKey")
            )
            + b"\n"
        )

    def command(self, *arguments, data=b""):
        output = io.StringIO()
        with (
            patch.object(admin, "check_owner"),
            patch("sys.argv", ["admin", *arguments]),
            patch("sys.stdin", SimpleNamespace(buffer=io.BytesIO(data))),
            contextlib.redirect_stdout(output),
        ):
            code = admin.main()
        self.assertNotIn(self.secret, output.getvalue())
        reply = json.loads(output.getvalue())
        self.assertEqual(reply["schema_version"], 1)
        return reply, code

    def test_import_complete_reuses_identity_and_works_after_source_is_removed(self):
        path = self.root / "download.conf"
        path.write_bytes(self.data + b"# copied key " + self.secret.encode() + b"\n")

        def invoke(arguments, data):
            reply, code = self.command(*arguments, data=data)
            reply.pop("schema_version")
            return reply, code

        with (
            patch.object(cli.os, "geteuid", return_value=1000),
            patch.object(cli, "_call_admin", side_effect=invoke) as call,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(
                cli.main(["import", str(path), "first", "--port", "1081", "--json"]), 0
            )
        self.assertNotIn(str(path), call.call_args.args[0])
        self.assertNotIn(self.secret, " ".join(call.call_args.args[0]))
        self.assertEqual(
            path.read_bytes(), self.data + b"# copied key " + self.secret.encode() + b"\n"
        )
        path.unlink()
        first = self.store.get("first")
        second = self.store.add("second", self.data, "", "1082")
        self.assertEqual(first.key_id, second.key_id)
        self.assertEqual(first.wireguard.private_key, self.secret)
        self.assertEqual(first.port, 1081)
        self.assertEqual(len(self.store.keys.list()), 1)
        self.assertNotIn(self.secret, (self.store.directory / "first.json").read_text())
        (key_file,) = self.store.keys.directory.iterdir()
        self.assertEqual(stat.S_IMODE(key_file.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(key_file.parent.stat().st_mode), 0o700)

    def test_saved_or_new_key_for_missing_empty_and_placeholder(self):
        reply, code = self.command(
            "import",
            "-",
            "first",
            "--new-key",
            "office",
            data=self.secret.encode() + b"\n" + self.placeholder,
        )
        self.assertEqual(code, 0, reply)
        for name, data in [
            ("second", self.empty),
            ("third", self.missing),
            ("fourth", self.placeholder),
        ]:
            reply, code = self.command("import", "-", name, "--key", "office", data=data)
            self.assertEqual(code, 0, reply)
            self.assertEqual(self.store.get(name).wireguard.private_key, self.secret)
        self.assertEqual(
            self.command("keys", "info", "office")[0]["key"]["profiles"],
            ["first", "fourth", "second", "third"],
        )

    def test_menu_import_preview_does_not_write_and_save_rechecks_key_and_port(self):
        base = ["import", "-", "first", "--port=1081", "--new-key=office"]
        data = self.secret.encode() + b"\n" + self.placeholder
        preview, code = self.command("menu-data", "import-preview", *base, data=data)
        self.assertEqual(code, 0, preview)
        self.assertEqual(preview["key_name"], "office")
        self.assertEqual(self.store.keys.list(), [])
        self.assertEqual(self.store.list(), [])
        self.assertFalse(config.LOCK_FILE.exists())
        save = ["menu-data", "import-save", preview["client_public_key"], "office", *base]
        different = parse_wireguard(wireguard_fixture(2)).private_key.encode()
        self.assertEqual(self.command(*save, data=different + b"\n" + self.placeholder)[1], 4)
        other = self.store.add("second", wireguard_fixture(2), "", "1081")
        self.assertEqual(self.command(*save, data=data)[1], 2)
        self.assertEqual(self.store.list(), [other])
        self.store.delete(other)
        result, code = self.command(*save, data=data)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.store.get("first").key_id, preview["client_public_key"])

    def test_menu_key_preview_and_manager_reject_stale_identity_and_references(self):
        data = self.secret.encode() + b"\n"
        preview, code = self.command("menu-data", "key-preview", "keys", "add", "Back", data=data)
        self.assertEqual(code, 0, preview)
        self.assertTrue(preview["created"])
        self.assertEqual(self.store.keys.list(), [])
        self.assertEqual(self.command("keys", "add", "Back", data=data)[1], 0)
        identity = preview["key"]["public_key"]
        wrong_identity = self.store.add("second", wireguard_fixture(2), "", None).key_id
        command = ["menu-data", "key-manage"]
        self.assertEqual(self.command(*command, wrong_identity, "keys", "delete", "Back")[1], 4)
        self.assertEqual(self.command("import", "-", "first", "--key=Back", data=self.empty)[1], 0)
        self.assertEqual(self.command(*command, identity, "keys", "rename", "Back", "office")[1], 0)
        blocked, code = self.command(*command, identity, "keys", "delete", "office")
        self.assertEqual(code, 2)
        self.assertIn("first", blocked["message"])

    def test_duplicate_uses_client_public_key_and_keeps_original_name(self):
        reply, code = self.command("keys", "add", "office", data=self.secret.encode() + b"\n")
        self.assertEqual(code, 0)
        self.assertTrue(reply["created"])
        alternate = bytearray(base64.b64decode(self.secret))
        alternate[0] ^= 1  # wg pubkey clamps these low bits before deriving the public key.
        reply, code = self.command("keys", "add", "clone", data=base64.b64encode(alternate) + b"\n")
        self.assertEqual(code, 0)
        self.assertFalse(reply["created"])
        self.assertEqual(reply["key"]["name"], "office")

    def test_rejects_malformed_input_and_conflicting_sources_without_writes(self):
        for args, data in (
            ([], self.placeholder),
            (["--key", "office"], self.data),
            (["--new-key", "office"], self.secret.encode() + b"\n" + self.data),
            (["--key", "office", "--new-key", "other"], self.placeholder),
            (["--key", "office", "--key", "other"], self.placeholder),
            (["--key", "office"], self.data.replace(self.secret.encode(), b"damaged-secret")),
            (["--key", "office"], self.empty.replace(b"[Peer]", b"PrivateKey =\n[Peer]")),
            (["--key", "office"], self.placeholder.replace(b"51820", b"99999")),
        ):
            with self.subTest(args=args):
                reply, code = self.command("import", "-", "first", *args, data=data)
                self.assertEqual(code, 2)
                self.assertNotIn("damaged-secret", reply["message"])
        self.assertEqual(self.store.keys.list(), [])
        self.assertEqual(self.store.list(), [])

    def test_cancel_or_json_never_sends_secret_or_calls_admin(self):
        for response in (KeyboardInterrupt(), EOFError(), ""):
            with (
                self.subTest(response=type(response)),
                patch.object(cli.sys, "stdin", SimpleNamespace(isatty=lambda: True)),
                patch.object(cli.getpass, "getpass", side_effect=[response]) as prompt,
                patch.object(cli, "_call_admin") as call,
                contextlib.redirect_stdout(io.StringIO()) as stdout,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(cli.main(["keys", "add", "office"]), 2)
                self.assertEqual(cli.main(["keys", "add", "office", "--json"]), 2)
                self.assertEqual(json.loads(stdout.getvalue())["schema_version"], 1)
                prompt.assert_called_once()
                call.assert_not_called()

    def test_interactive_import_cancel_in_selector_or_hidden_prompt(self):
        for selections in ([""], ["n", "office"]):
            with (
                self.subTest(selections=selections),
                patch.object(cli, "_read_import", return_value=self.placeholder),
                patch.object(cli.sys, "stdin", SimpleNamespace(isatty=lambda: True)),
                patch("builtins.input", side_effect=selections),
                patch.object(cli.getpass, "getpass", side_effect=KeyboardInterrupt()),
                patch.object(cli, "_call_admin", return_value=({"keys": []}, 0)) as call,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(cli.main(["import", "source.conf", "first"]), 2)
                call.assert_called_once_with(["keys", "list"], None)

    def test_rename_is_stable_and_delete_rejects_profile_and_recovery_references(self):
        first = self.store.add("first", self.data, "", None)
        self.store.add("second", wireguard_fixture(2), "", None)
        self.store.begin_replacement(first)
        reply, code = self.command("keys", "rename", "first", "office")
        self.assertEqual(code, 0, reply)
        self.assertEqual(reply["key"]["public_key"], first.key_id)
        for drop_profile in (False, True):
            if drop_profile:
                self.store.delete(first)
            reply, code = self.command("keys", "delete", "office")
            self.assertEqual(code, 2)
            self.assertIn("first", reply["message"])
        self.store.finish_replacement("first")
        self.assertEqual(self.command("keys", "delete", "office")[1], 0)
        self.assertEqual(len(self.store.keys.list()), 1)

    def test_failed_profile_save_removes_new_key_but_keeps_existing_key(self):
        first = self.store.add("first", self.data, "", None)
        for data in (self.data, wireguard_fixture(2)):
            with patch.object(config, "write_json", side_effect=VpnError("write failed")):
                reply, code = self.command("import", "-", "second", data=data)
                self.assertEqual(code, 1, reply)
            self.assertEqual([key.public_key for key in self.store.keys.list()], [first.key_id])
            self.assertEqual(self.store.list(), [first])

    def test_failed_key_save_leaves_profile_unpublished(self):
        with patch.object(config, "write_file", side_effect=VpnError("write failed")):
            self.assertEqual(self.command("import", "-", "first", data=self.data)[1], 1)
        self.assertEqual(self.store.keys.list(), [])
        self.assertEqual(self.store.list(), [])

    def test_migration_failure_preserves_old_tree_then_retry_deduplicates_and_keeps_backup(self):
        sources = {}
        for name, data in (
            ("first", self.data),
            ("second", self.data),
            ("first.previous", wireguard_fixture(2)),
        ):
            path = self.store.directory / f"{name}.json"
            config.write_json(
                path, {"wireguard": data.decode(), "port": None, "label": "Old label"}
            )
            sources[path] = path.read_bytes()
        self.assertIsNone(self.store.get("first").key_id)
        for dependency in ("write_file", "exchange_directories"):
            with (
                patch.object(config, dependency, side_effect=VpnError("write failed")),
                self.assertRaisesRegex(VpnError, "write failed"),
            ):
                self.store.migrate()
            self.assertEqual({path: path.read_bytes() for path in sources}, sources)
            self.assertEqual(self.store.keys.list(), [])
        self.store.migrate()
        current = self.store.get("first")
        self.assertTrue(current.replacement_pending)
        self.assertEqual(current.key_id, self.store.get("second").key_id)
        self.assertEqual(current.label, "Old label")
        self.assertEqual(current.wireguard, parse_wireguard(self.data))
        self.assertEqual(len(self.store.keys.list()), 2)
        for path in sources:
            saved = config.read_json(path)
            self.assertNotIn("PrivateKey", saved["wireguard"])
            self.assertIn("key_id", saved)
        snapshot = {path: path.read_bytes() for path in sources}
        self.store.migrate()
        self.assertEqual({path: path.read_bytes() for path in sources}, snapshot)


class SharedKeyActivationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(root)
        self.profile = self.store.add("office", wireguard_fixture(), "", None)
        self.peer = self.store.add(
            "travel", wireguard_fixture(endpoint="203.0.113.9:51820"), "", None
        )
        netns = root / "netns"
        netns.mkdir()
        (netns / "vpm-travel").touch()
        self.enterContext(patch.object(connections.namespace, "NETNS_DIR", netns))
        self.enterContext(
            patch.multiple(
                config,
                RUNTIME_DIR=root,
                STATE_DIR=root,
                LOCK_FILE=root / "changes.lock",
            )
        )
        self.command = self.enterContext(
            patch.object(connections, "run", side_effect=self.live_keys)
        )
        self.enterContext(
            patch.object(connections, "_profile_endpoint", return_value="203.0.113.8:51820")
        )
        self.create = self.enterContext(patch.object(connections.namespace, "create_namespace"))

    def live_keys(self, args, **kwargs):
        assert args[-4:] == ["wg", "show", "all", "public-key"]
        data = f"vpm-travel\t{self.peer.key_id}\n".encode() if args[0] == "ip" else b""
        return CompletedProcess(args, 0, stdout=data)

    def test_worker_path_checks_live_key_under_lock_before_configuring(self):
        with self.assertRaisesRegex(BusyError, "travel"):
            connections.setup_network(self.profile)
        self.create.assert_not_called()
        self.command.side_effect = lambda args, **kwargs: CompletedProcess(args, 0, stdout=b"")
        with config.change_lock(connections.activation_lock()), self.assertRaises(BusyError):
            connections.setup_network(self.profile)
        connections.setup_network(self.profile)
        self.create.assert_called_once()

    def test_main_device_conflicts_with_isolated_profile(self):
        response = f"{main_vpn.main_guard.DEVICE}\t{self.profile.key_id}\n".encode()
        self.command.side_effect = lambda args, **kwargs: CompletedProcess(args, 0, stdout=response)
        with (
            patch.object(main_vpn, "current", return_value=SimpleNamespace(profile="primary")),
            self.assertRaisesRegex(BusyError, "primary"),
        ):
            connections.check_key_available(self.profile)

    def test_manual_autostart_and_reconnect_leave_other_services_alone(self):
        options = parse_arguments(["restart", "office"])
        with (
            patch.object(main_vpn, "current", return_value=None),
            patch.object(automatic.systemd, "change_services") as services,
            patch.object(automatic.systemd, "timer_enabled", return_value=True),
            patch.object(automatic.systemd, "configure_timer"),
            patch.object(automatic, "ProfileStore", return_value=self.store),
            patch.object(
                automatic,
                "_observe_profile",
                return_value=automatic.Observation(automatic.Issue.LINK),
            ),
            patch.object(automatic, "monotonic", return_value=100) as clock,
        ):
            with self.assertRaisesRegex(BusyError, "travel"):
                admin._change("restart", options, self.store, b"")
            automatic.configure(self.profile, "on", "profile")
            automatic.tick("office")
            status = automatic.configure(self.profile, "status", "")
            self.assertEqual(status["reconnect"], "blocked")
            self.assertEqual(status["reconnect_attempts"], 0)
            self.assertIn("travel", status["reconnect_reason"])
            clock.return_value = 1000
            automatic.tick("office")
            self.assertEqual(automatic.configure(self.profile, "status", ""), status)
            services.assert_not_called()
