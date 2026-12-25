import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from test_profiles import wireguard_fixture

from vpn_manager.errors import VpnError
from vpn_manager.services import connections, proxy
from vpn_manager.services.profiles import ProfileStore
from vpn_manager.wg_config import parse_wireguard


class ReplacementTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.directory = Path(temporary)
        self.store = ProfileStore(self.directory)
        self.old = self.store.add("profile-a", wireguard_fixture(), "Old label", "18001")
        self.data = wireguard_fixture(2)
        self.enterContext(patch.object(connections.config, "RUNTIME_DIR", self.directory))
        self.state = self.enterContext(patch.object(connections.systemd, "service_state"))
        self.state.return_value = "active"
        self.stop = self.enterContext(patch.object(connections, "_stop_for_replacement"))
        self.start = self.enterContext(patch.object(connections, "start"))
        self.enterContext(patch.object(connections, "check_key_available"))
        self.exists = self.enterContext(
            patch.object(
                connections.namespace,
                "namespace_exists",
                return_value=False,
            )
        )

    def test_double_failure_preserves_previous_profile_and_never_starts_it_early(self):
        self.stop.side_effect = [None, VpnError("stop failed")]
        with self.assertRaisesRegex(VpnError, "pengganti mungkin masih aktif"):
            connections.replace_config(self.store, self.old, self.data, Mock(return_value=False))
        saved = ProfileStore(self.directory).get(self.old.name)
        self.assertEqual(saved.wireguard, self.old.wireguard)
        self.assertEqual(saved.port, self.old.port)
        self.assertEqual(saved.label, self.old.label)
        self.start.assert_called_once()

    def _simulate_pending_rollback(self) -> ProfileStore:
        self.stop.side_effect = [None, VpnError("stop failed")]
        with self.assertRaisesRegex(VpnError, "pengganti mungkin masih aktif"):
            connections.replace_config(self.store, self.old, self.data, Mock(return_value=False))
        self.stop.side_effect = None
        return ProfileStore(self.directory)

    def test_pending_rollback_blocks_import_until_recovery(self):
        store = self._simulate_pending_rollback()
        for data in (self.data, wireguard_fixture(3)):
            with self.subTest(), self.assertRaisesRegex(VpnError, "vpn down profile-a"):
                store.add("other", data, "", "18002")
        self.assertFalse((self.directory / "other.json").exists())
        connections.recover_replacement(store, self.old.name)
        imported = store.add("other", self.data, "", "18002")
        self.assertEqual(imported.wireguard, parse_wireguard(self.data))

    def test_pending_rollback_blocks_replacement_before_stopping_other_profile(self):
        other = self.store.add("other", wireguard_fixture(3), "", "18002")
        store = self._simulate_pending_rollback()
        self.stop.reset_mock()
        with self.assertRaisesRegex(VpnError, "vpn down profile-a"):
            connections.replace_config(store, other, self.data, Mock(return_value=True))
        self.stop.assert_not_called()
        self.assertEqual(store.get(other.name), other)
        connections.recover_replacement(store, self.old.name)
        updated = connections.replace_config(store, other, self.data, Mock(return_value=True))
        self.assertEqual(updated.wireguard, parse_wireguard(self.data))

    def test_pending_rollback_allows_port_change_on_unrelated_stopped_profile(self):
        other = self.store.add("other", wireguard_fixture(3), "", "18002")
        store = self._simulate_pending_rollback()
        updated = proxy.set_port(store, other, "18003")
        self.assertEqual(store.get(other.name).port, 18003)
        self.assertEqual(updated.wireguard, other.wireguard)
        self.assertTrue(store.get(self.old.name).replacement_pending)

    def test_restart_only_after_stop_and_restore(self):
        events = []
        self.stop.side_effect = lambda _name: events.append("stop")
        self.start.side_effect = lambda profile, **_args: events.append(profile.wireguard)
        with self.assertRaisesRegex(VpnError, "dipulihkan"):
            connections.replace_config(
                self.store, self.old, self.data, Mock(side_effect=[False, True])
            )
        self.assertEqual(events, ["stop", parse_wireguard(self.data), "stop", self.old.wireguard])
        self.assertEqual(self.store.get(self.old.name), self.old)

    def test_uses_on_disk_backup_after_process_interruption(self):
        self.start.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            connections.replace_config(self.store, self.old, self.data, Mock())
        reloaded = ProfileStore(self.directory)
        self.assertTrue(reloaded.get(self.old.name).replacement_pending)
        backup = self.directory / "profile-a.previous.json"
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.start.reset_mock()
        self.start.side_effect = None
        connections.recover_replacement(reloaded, self.old.name)
        self.assertEqual(reloaded.get(self.old.name), self.old)
        self.start.assert_not_called()

    def test_success_keeps_name_port_and_removes_backup(self):
        candidate = connections.replace_config(
            self.store,
            self.old,
            self.data,
            Mock(
                return_value=True,
            ),
        )
        self.assertEqual(self.store.get(self.old.name), candidate)
        self.assertEqual(candidate.port, self.old.port)
        self.assertFalse(candidate.replacement_pending)
        self.assertFalse((self.directory / "profile-a.previous.json").exists())

    def test_rollback_restart_failure_keeps_backup_and_restored_configuration(self):
        self.start.side_effect = [None, VpnError("restart failed")]
        with self.assertRaisesRegex(VpnError, "layanan lama belum berhasil"):
            connections.replace_config(self.store, self.old, self.data, Mock(return_value=False))
        saved = self.store.get(self.old.name)
        self.assertTrue(saved.replacement_pending)
        self.assertEqual(saved.wireguard, self.old.wireguard)

    def test_restore_write_failure_keeps_backup_and_stops_candidate(self):
        with (
            patch.object(self.store, "restore_previous", side_effect=VpnError("write failed")),
            self.assertRaisesRegex(VpnError, "berkas profil belum pulih"),
        ):
            connections.replace_config(self.store, self.old, self.data, Mock(return_value=False))
        self.assertEqual(self.stop.call_count, 2)
        self.start.assert_called_once()
        self.assertTrue(self.store.get(self.old.name).replacement_pending)
        connections.recover_replacement(self.store, self.old.name)
        self.assertEqual(self.store.get(self.old.name), self.old)

    def test_cleanup_failure_leaves_the_old_configuration_available(self):
        original_unlink = Path.unlink

        def fail_backup_unlink(path, *args, **kwargs):
            if path.name == "profile-a.previous.json":
                raise PermissionError("cannot remove backup")
            return original_unlink(path, *args, **kwargs)

        with (
            patch.object(Path, "unlink", fail_backup_unlink),
            self.assertRaisesRegex(VpnError, "penutupan catatan pemulihan gagal"),
        ):
            connections.replace_config(self.store, self.old, self.data, Mock(return_value=True))

        saved = self.store.get(self.old.name)
        self.assertTrue(saved.replacement_pending)
        self.assertEqual(saved.wireguard, parse_wireguard(self.data))
        self.assertEqual(self.store.restore_previous(self.old.name), self.old)

    def test_backup_stays_available_when_disk_restore_and_service_stop_fail(self):
        self.stop.side_effect = [None, VpnError("stop failed")]
        verify = Mock(return_value=False)
        with (
            patch.object(self.store, "restore_previous", side_effect=VpnError("write failed")),
            self.assertRaisesRegex(VpnError, "berkas profil belum pulih.*mungkin masih aktif"),
        ):
            connections.replace_config(self.store, self.old, self.data, verify)
        self.start.assert_called_once()
        self.stop.side_effect = None
        reloaded = ProfileStore(self.directory)
        connections.recover_replacement(reloaded, self.old.name)
        self.assertEqual(reloaded.get(self.old.name), self.old)

    def test_check_stopped_rejects_lingering_namespace_or_unit(self):
        self.state.side_effect = ["inactive", "active"]
        with self.assertRaisesRegex(VpnError, "Unit profil masih berjalan"):
            connections._assert_stopped(self.old.name)
        self.state.side_effect = None
        self.state.return_value = "inactive"
        self.exists.return_value = True
        with self.assertRaisesRegex(VpnError, "Ruang jaringan profil masih ada"):
            connections._assert_stopped(self.old.name)

    def test_pending_backup_keeps_a_reference_to_the_old_key(self):
        self.store.begin_replacement(self.old)
        candidate = self.store.get(self.old.name)
        self.store.save(replace(candidate, wireguard=parse_wireguard(self.data)))
        self.assertEqual(self.store.key_references()[self.old.key_id], [self.old.name])

    def test_first_stop_failure_keeps_file_and_prevents_candidate_start(self):
        self.stop.side_effect = VpnError("stop failed")
        with self.assertRaisesRegex(VpnError, "layanan lama"):
            connections.replace_config(self.store, self.old, self.data, Mock())
        saved = self.store.get(self.old.name)
        self.assertTrue(saved.replacement_pending)
        self.assertEqual(saved.wireguard, self.old.wireguard)
        self.start.assert_not_called()
