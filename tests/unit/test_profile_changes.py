import contextlib
import io
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager import admin, cli, config
from vpn_manager.errors import BusyError
from vpn_manager.services import automatic, connections, duplicate_ip, main_vpn, proxy
from vpn_manager.services.profiles import ProfileStore
from vpn_manager.wg_config import parse_wireguard


class ProfileChangeTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        directory = root / "profiles"
        directory.mkdir()
        self.store = ProfileStore(directory)
        self.original = self.store.add("lab", wireguard_fixture(), "Office", "1081")
        self.source = root / "downloads" / "location.conf"
        self.source.parent.mkdir()
        self.new_data = wireguard_fixture(2, endpoint="location.example:51821")
        self.source.write_bytes(self.new_data)
        self.enterContext(
            patch.multiple(
                config,
                RUNTIME_DIR=root,
                LOCK_FILE=root / "changes.lock",
                STATE_DIR=root,
            )
        )
        duplicate_ip.save_setting("lab", False)
        config.profile_confirmation_key(create=True)
        self.enterContext(patch.object(admin, "ProfileStore", return_value=self.store))
        self.enterContext(patch.object(admin, "check_owner"))
        self.enterContext(patch.object(cli.os, "geteuid", return_value=1000))
        self.enterContext(
            patch.object(connections.namespace, "namespace_exists", return_value=False)
        )
        self.main = self.enterContext(patch.object(main_vpn, "current", return_value=None))
        self.states = {}
        self.enterContext(
            patch.object(
                connections.systemd,
                "service_state",
                side_effect=(lambda unit: self.states.get(unit, "inactive")),
            )
        )
        self.services = self.enterContext(
            patch.object(
                connections.systemd,
                "change_services",
                side_effect=self.service_change,
            )
        )
        self.available = self.enterContext(patch.object(connections, "check_key_available"))
        self.verify = self.enterContext(
            patch.object(admin, "_verify_replacement", return_value=True)
        )
        self.enterContext(patch.object(cli, "_call_admin", side_effect=self.via_admin))

    def service_change(self, action, *units):
        for unit in units:
            self.states[unit] = "active" if action == "start" else "inactive"

    def via_admin(self, arguments, data=None):
        result = io.StringIO()
        with (
            patch("sys.argv", ["admin", *arguments]),
            patch("sys.stdin", SimpleNamespace(buffer=io.BytesIO(data or b""))),
            contextlib.redirect_stdout(result),
        ):
            code = admin.main()
        text = result.getvalue()
        self.assertNotIn(self.original.wireguard.private_key, text)
        self.assertNotIn(parse_wireguard(self.new_data).private_key, text)
        report = json.loads(text)
        self.assertEqual(report.pop("schema_version"), 1)
        return report, code

    def run_cli(self, *arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = cli.main([*arguments, "--json"])
        report = json.loads(output.getvalue())
        self.assertEqual(report["schema_version"], 1)
        return report, code

    def location(self, *options):
        return ("change-location", "lab", str(self.source), *options)

    def online(self, *, proxy_up=True):
        self.states[connections.network_unit("lab")] = "active"
        if proxy_up:
            for unit in proxy.proxy_units("lab"):
                self.states[unit] = "active"
        proxy.record_request(self.original)
        self.enterContext(
            patch.object(
                proxy,
                "start",
                side_effect=lambda profile, store: connections.systemd.change_services(
                    "start", *proxy.proxy_units(profile.name)
                ),
            )
        )

    def test_empty_missing_placeholder_and_matching_keys_keep_current_key(self):
        original_key = self.original.wireguard.private_key.encode()
        base = self.new_data.replace(
            parse_wireguard(self.new_data).private_key.encode(), original_key
        )
        missing = b"\n".join(
            line for line in base.splitlines() if not line.startswith(b"PrivateKey")
        )
        for data in (
            base,
            base.replace(original_key, b""),
            missing,
            base.replace(original_key, b"<insert_your_private_key_here>"),
        ):
            with self.subTest(source_type=len(data)):
                self.source.write_bytes(data)
                preview, code = self.run_cli(*self.location("--dry-run", "--label", "New office"))
                self.assertEqual(code, 0, preview)
                self.assertEqual(preview["after"]["client_public_key"], self.original.key_id)
                self.assertEqual(preview["after"]["endpoint"], "location.example:51821")
                self.assertFalse(preview["reconnect"])
                self.assertEqual(self.source.read_bytes(), data)
                self.assertEqual(self.store.get("lab"), self.original)
        self.assertEqual(self.run_cli(*self.location("--apply", "--label", "New office"))[1], 0)
        saved = self.store.get("lab")
        self.assertEqual(
            (saved.key_id, saved.port, saved.label), (self.original.key_id, 1081, "New office")
        )
        self.assertEqual(saved.wireguard.endpoint_host, "location.example")
        self.services.assert_not_called()

    def test_different_file_key_requires_choice_and_can_be_kept_or_used(self):
        result, code = self.run_cli(*self.location("--dry-run"))
        self.assertEqual(code, 2)
        self.assertIn("--keep-key", result["message"])
        self.assertIn("--use-file-key", result["message"])
        preview, code = self.run_cli(*self.location("--keep-key", "--dry-run"))
        self.assertEqual(code, 0, preview)
        self.assertEqual(preview["after"]["client_public_key"], self.original.key_id)
        selected, code = self.run_cli(*self.location("--use-file-key", "--apply"))
        self.assertEqual(code, 0, selected)
        self.assertNotEqual(self.store.get("lab").key_id, self.original.key_id)
        self.assertEqual(self.source.read_bytes(), self.new_data)
        self.assertEqual(len(self.store.keys.list()), 2)
        self.services.assert_not_called()

    def test_online_change_key_rechecks_consent_and_preserves_state(self):
        key, _ = self.store.keys.prepare(parse_wireguard(self.new_data).private_key, "second")
        self.store.keys.save(key)
        self.online()
        retry = automatic.Retry("profile", 2, 500)
        automatic._save("lab", retry)
        path = config.STATE_DIR / "vpm-lab.autostart"
        config.write_json(path, "profile")
        args = ("change-key", "lab", "second")
        preview, code = self.run_cli(*args, "--dry-run")
        self.assertEqual(code, 0, preview)
        self.assertTrue(preview["reconnect"])
        self.assertTrue(preview["proxy_requested"])
        self.assertEqual(self.run_cli(*args, "--apply")[1], 2)
        self.assertEqual(self.run_cli(*args, "--apply", "--confirm", "0" * 16)[1], 4)
        unit = connections.network_unit("lab")
        self.states[unit] = "inactive"
        self.assertEqual(self.run_cli(*args, "--apply", "--confirm", preview["confirmation"])[1], 4)
        self.states[unit] = "active"
        self.services.assert_not_called()
        self.assertFalse(self.store.get("lab").replacement_pending)
        with patch.object(automatic, "monotonic", return_value=100):
            self.assertEqual(
                self.run_cli(*args, "--apply", "--confirm", preview["confirmation"])[1], 0
            )
        saved = self.store.get("lab")
        self.assertEqual(saved.key_id, key.public_key)
        self.assertEqual(saved.wireguard.endpoint_host, self.original.wireguard.endpoint_host)
        self.assertEqual(saved.wireguard.peer_key, self.original.wireguard.peer_key)
        self.assertEqual((saved.name, saved.port, saved.label), ("lab", 1081, "Office"))
        self.assertEqual(automatic._state("lab"), replace(retry, connected_at=100))
        self.assertEqual(config.read_json(path), "profile")
        self.assertTrue(proxy.requested("lab"))
        self.assertEqual(self.states[proxy.proxy_units("lab")[0]], "active")
        self.assertEqual(self.store.keys.by_name("lab").public_key, self.original.key_id)

    def test_rejects_token_after_proxy_unit_status_changes_without_stopping_it(self):
        self.online(proxy_up=False)
        args = self.location("--keep-key")
        preview, code = self.run_cli(*args, "--dry-run")
        self.assertEqual(code, 0, preview)
        self.states[proxy.proxy_units("lab")[0]] = "failed"
        result, code = self.run_cli(*args, "--apply", "--confirm", preview["confirmation"])
        self.assertEqual(code, 4, result)
        self.services.assert_not_called()
        self.assertEqual(self.store.get("lab"), self.original)

    def test_confirmation_fails_closed_when_installation_key_is_missing(self):
        self.online()
        args = self.location("--keep-key")
        preview, code = self.run_cli(*args, "--dry-run")
        self.assertEqual(code, 0, preview)
        key_file = config.STATE_DIR / "profile-confirmation.key"
        key_file.unlink()
        for options in (("--dry-run",), ("--apply", "--confirm", preview["confirmation"])):
            result, code = self.run_cli(*args, *options)
            self.assertEqual(code, 1, result)
            self.assertIn("Profile confirmation key is unavailable", result["message"])
            self.assertFalse(key_file.exists())
        self.services.assert_not_called()
        self.assertEqual(self.store.get("lab"), self.original)

    def test_rejects_token_after_effective_wireguard_settings_change(self):
        self.online()
        original_data = wireguard_fixture()
        psk_before = parse_wireguard(wireguard_fixture(3)).private_key
        psk_after = parse_wireguard(wireguard_fixture(4)).private_key
        candidate_data = self.new_data.replace(
            b"[Peer]\n",
            f"[Peer]\nPresharedKey = {psk_before}\n".encode(),
        )
        args = self.location("--keep-key")
        cases = (
            (
                "candidate DNS",
                original_data,
                candidate_data.replace(b"DNS = 10.20.0.1", b"DNS = 10.20.0.3"),
            ),
            (
                "current DNS",
                original_data.replace(b"DNS = 10.20.0.1", b"DNS = 10.20.0.3"),
                candidate_data,
            ),
            (
                "address",
                original_data,
                candidate_data.replace(b"Address = 10.20.0.2/32", b"Address = 10.20.0.5/32"),
            ),
            (
                "allowed IPs",
                original_data,
                candidate_data.replace(
                    b"AllowedIPs = 0.0.0.0/0", b"AllowedIPs = 0.0.0.0/0, 10.51.0.0/24"
                ),
            ),
            (
                "MTU",
                original_data.replace(b"[Interface]\n", b"[Interface]\nMTU = 1400\n"),
                candidate_data,
            ),
            ("keepalive", original_data, candidate_data + b"PersistentKeepalive = 25\n"),
            (
                "preshared key",
                original_data,
                candidate_data.replace(psk_before.encode(), psk_after.encode()),
            ),
        )
        for field, current_data, changed_data in cases:
            with self.subTest(field=field):
                self.store.save(self.original)
                self.source.write_bytes(candidate_data)
                preview, code = self.run_cli(*args, "--dry-run")
                self.assertEqual(code, 0, preview)
                current = self.store.save(
                    replace(self.original, wireguard=parse_wireguard(current_data))
                )
                self.source.write_bytes(changed_data)
                result, code = self.run_cli(*args, "--apply", "--confirm", preview["confirmation"])
                self.assertEqual(code, 4, result)
                self.assertIn("Run the preview again", result["message"])
                self.assertEqual(self.store.get("lab"), current)
                self.services.assert_not_called()
                for secret in (psk_before, psk_after):
                    self.assertNotIn(secret, json.dumps(preview) + json.dumps(result))

        self.store.save(self.original)
        self.source.write_bytes(candidate_data)
        preview, code = self.run_cli(*args, "--dry-run")
        self.assertEqual(code, 0, preview)
        self.source.write_bytes(b"# Updated comment\n" + candidate_data)
        applied, code = self.run_cli(*args, "--apply", "--confirm", preview["confirmation"])
        self.assertEqual(code, 0, applied)
        self.assertNotIn(psk_before, json.dumps(applied))
        expected = replace(
            parse_wireguard(candidate_data), private_key=self.original.wireguard.private_key
        )
        self.assertEqual(self.store.get("lab").wireguard, expected)

    def test_saved_key_selection_and_conflict_before_any_service_change(self):
        other = self.store.add("other", self.new_data, "", None)
        self.online()
        self.available.side_effect = BusyError("Private key is already active on other.")
        reply, code = self.run_cli(
            *self.location("--key", "other", "--apply", "--confirm", "a" * 16)
        )
        self.assertEqual(code, 4, reply)
        self.assertIn("other", reply["message"])
        self.assertEqual(self.available.call_args.args[0].key_id, other.key_id)
        self.services.assert_not_called()
        self.assertEqual(self.store.get("lab"), self.original)
        from vpn_manager.services.main_vpn import MainVPN, main_guard

        self.main.return_value = MainVPN(
            "lab", "a" * 32, "198.51.100.1", main_guard.Guard(("eth-lab",), (), False, False)
        )
        self.assertEqual(self.run_cli("change-key", "lab", "other", "--dry-run")[1], 2)
        self.services.assert_not_called()

    def test_online_location_restores_key_and_inactive_proxy_request(self):
        self.online(proxy_up=False)
        args = self.location("--use-file-key")
        preview, code = self.run_cli(*args, "--dry-run")
        self.assertEqual(code, 0, preview)
        self.verify.side_effect = [False, True]
        result, code = self.run_cli(*args, "--apply", "--confirm", preview["confirmation"])
        self.assertEqual(code, 1, result)
        self.assertIn("Koneksi lama terverifikasi", result["message"])
        self.assertEqual(self.store.get("lab"), self.original)
        self.assertTrue(proxy.requested("lab"))
        self.assertEqual(self.states[proxy.proxy_units("lab")[0]], "inactive")
        self.assertEqual(self.states[connections.network_unit("lab")], "active")

    def test_recovery_reserves_both_keys_after_old_file_is_restored(self):
        self.online()
        args = self.location("--use-file-key")
        preview, _ = self.run_cli(*args, "--dry-run")
        self.verify.return_value = False
        result, code = self.run_cli(*args, "--apply", "--confirm", preview["confirmation"])
        self.assertEqual(code, 1, result)
        self.assertIn("Koneksi lama belum terverifikasi", result["message"])
        restored = self.store.get("lab")
        self.assertTrue(restored.replacement_pending)
        self.assertEqual(restored.key_id, self.original.key_id)
        for name in ("lab", preview["after"]["key_name"]):
            report, code = self.run_cli("keys", "delete", name)
            self.assertEqual(code, 2, report)
            self.assertIn("referenced by", report["message"])

    def test_preview_confirmation_can_be_cancelled_at_terminal(self):
        self.online()
        with (
            patch("sys.stdin", SimpleNamespace(isatty=lambda: True)),
            patch("builtins.input", return_value="n"),
            contextlib.redirect_stdout(io.StringIO()) as output,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(cli.main([*self.location("--keep-key", "--apply"), "--no-color"]), 2)
        self.assertIn("location.example:51821", output.getvalue())
        self.services.assert_not_called()
        self.assertEqual(self.store.get("lab"), self.original)
