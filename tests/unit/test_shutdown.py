import argparse
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager import admin
from vpn_manager.errors import VpnError
from vpn_manager.linux import systemd
from vpn_manager.services import connections, proxy
from vpn_manager.services.profiles import ProfileStore


class ShutdownTests(unittest.TestCase):
    @patch("vpn_manager.linux.systemd.run")
    def test_stop_job_does_not_report_success_when_unit_is_failed(self, run):
        run.side_effect = [
            subprocess.CompletedProcess([], 0),
            subprocess.CompletedProcess([], 0, stdout=b"failed\n"),
        ]
        with self.assertRaisesRegex(VpnError, "belum berhenti normal"):
            systemd.change_services("stop", "vpn-manager-proxy@lab.service")

    def test_down_reports_inactive_and_does_not_wait_for_any_network_probe(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        runtime = Path(temporary)
        store = ProfileStore(runtime)
        profile = store.add("lab", wireguard_fixture(), "", "18001")
        (runtime / "lab.wanted").touch()
        (runtime / "lab.proxy").touch()
        self.enterContext(
            patch.multiple(connections.config, RUNTIME_DIR=runtime, STATE_DIR=runtime)
        )
        link = self.enterContext(
            patch.object(connections.namespace, "link_is_up", return_value=False)
        )
        self.enterContext(
            patch.object(connections.namespace, "namespace_exists", return_value=False)
        )
        probe = self.enterContext(patch("vpn_manager.linux.probes.public_ip"))
        run = self.enterContext(patch("vpn_manager.linux.systemd.run"))
        active = dict.fromkeys(
            (connections.network_unit(profile.name), *proxy.proxy_units(profile.name)), True
        )

        def system_command(argv, **_kwargs):
            if argv[1] == "stop":
                for unit in argv[2:]:
                    active[unit] = False
                return subprocess.CompletedProcess(argv, 0)
            state = b"active" if active[argv[-1]] else b"inactive"
            return subprocess.CompletedProcess(argv, 0, stdout=state)

        run.side_effect = system_command
        report = admin._change("down", argparse.Namespace(profile=profile.name), store, b"")
        self.assertEqual(report["tunnel_unit"], "inactive")
        self.assertEqual(report["tunnel_link"], "down")
        self.assertEqual(report["proxy_unit"], "inactive")
        self.assertFalse(report["proxy_listening"])
        self.assertEqual(report["state"], "inactive")
        self.assertFalse(report["ready"])
        self.assertFalse((runtime / "lab.proxy").exists())
        self.assertFalse((runtime / "lab.wanted").exists())
        link.assert_called_once()
        probe.assert_not_called()

    @patch("vpn_manager.linux.systemd.run")
    def test_journal_keeps_manager_timeouts_and_filters_raw_data(self, run):
        unit = "vpn-manager-proxy@lab.service"
        events = [
            {
                "MESSAGE": f"{unit}: State 'stop-sigterm' timed out. Killing.",
                "UNIT": unit,
                "_PID": "1",
            },
            {"MESSAGE": "raw secret", "UNIT_RESULT": "timeout", "UNIT": unit, "_PID": "1"},
            {"MESSAGE": "VPN Manager: proxy siap.", "_SYSTEMD_UNIT": unit},
            {"MESSAGE": "raw secret", "_SYSTEMD_UNIT": unit},
            {"MESSAGE": "VPN Manager: proxy siap.", "_SYSTEMD_UNIT": "other.service"},
            {"MESSAGE": "forged", "UNIT_RESULT": "signal", "UNIT": unit, "_PID": "321"},
        ]
        data = "\n".join(map(json.dumps, events)) + "\ninvalid json"
        run.return_value = subprocess.CompletedProcess([], 0, stdout=data.encode())
        self.assertEqual(
            systemd.read_journal(unit),
            [
                f"{unit} — systemd: Penghentian layanan melewati batas waktu.",
                f"{unit} — systemd: Layanan melewati batas waktu.",
                "VPN Manager: proxy siap.",
            ],
        )
