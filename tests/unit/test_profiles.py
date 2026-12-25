import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vpn_manager.errors import InputError, VpnError
from vpn_manager.services import connections
from vpn_manager.services.profiles import ProfileStore
from vpn_manager.wg_config import parse_wireguard


def wireguard_fixture(key_byte: int = 1, endpoint: str = "203.0.113.8:51820") -> bytes:
    fake_key = base64.b64encode(bytes([key_byte]) * 32).decode()
    fake_peer = base64.b64encode(bytes([100]) * 32).decode()
    return (
        "[Interface]\n"
        f"PrivateKey = {fake_key}\n"
        "Address = 10.20.0.2/32\n"
        "DNS = 10.20.0.1\n"
        "[Peer]\n"
        f"PublicKey = {fake_peer}\n"
        "AllowedIPs = 0.0.0.0/0\n"
        f"Endpoint = {endpoint}\n"
    ).encode("ascii")


class WireGuardValidationTests(unittest.TestCase):
    def test_accepts_surfshark_style_profile_and_formats_setconf_without_hooks(self):
        profile = parse_wireguard(wireguard_fixture(endpoint="server.example:51820"))
        self.assertEqual(profile.addresses, ("10.20.0.2/32",))
        self.assertFalse(profile.has_ipv6)
        self.assertNotIn(profile.private_key, repr(profile))
        rendered = profile.setconf("203.0.113.1:51820")
        self.assertIn(b"Endpoint = 203.0.113.1:51820", rendered)
        self.assertNotIn(b"DNS", rendered)

    def test_rejects_invalid_and_executable_options_without_echoing_data(self):
        sample = wireguard_fixture()
        for bad in (
            sample.replace(b"[Peer]", b"PostUp = this-is-secret\n[Peer]"),
            sample.replace(b"10.20.0.1", b"127.0.0.53"),
            sample.replace(b"0.0.0.0/0", b"10.0.0.1/8"),
            sample + b"[Peer]\n",
            sample.replace(b"51820", b"65536"),
            sample.replace(b"PrivateKey = ", b"PrivateKey = x"),
        ):
            with self.subTest():
                with self.assertRaises(InputError) as caught:
                    parse_wireguard(bad)
                self.assertNotIn("this-is-secret", str(caught.exception))

    def test_same_internal_address_different_keys_is_allowed_and_port_conflicts_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory))
            first = store.add("profile-a", wireguard_fixture(), "First", "18001")
            second = store.add("profile-b", wireguard_fixture(2), "Second", "18002")
            self.assertEqual(first.wireguard.addresses, second.wireguard.addresses)
            self.assertEqual(store.get("profile-a"), first)
            with self.assertRaises(InputError):
                store.add("profile-c", wireguard_fixture(3), "", "18001")
            shared = store.add("profile-c", wireguard_fixture(), "", "18003")
            self.assertEqual(shared.key_id, first.key_id)
            with self.assertRaises(InputError):
                store.add("../bad", wireguard_fixture(3), "", None)
            self.assertEqual(
                [item.name for item in store.list()], ["profile-a", "profile-b", "profile-c"]
            )

    @patch("vpn_manager.services.connections._stop_for_replacement")
    @patch("vpn_manager.services.connections.check_key_available")
    @patch("vpn_manager.services.connections.start")
    @patch("vpn_manager.services.connections.systemd.service_state", return_value="active")
    def test_replacement_preserves_old_file_if_service_start_fails(
        self, _state, start, _key, _stop
    ):
        for proxy_wanted in (False, True):
            with (
                self.subTest(proxy_wanted=proxy_wanted),
                tempfile.TemporaryDirectory() as directory,
            ):
                start.reset_mock()
                start.side_effect = [VpnError("setup failed"), None]
                workspace = Path(directory)
                runtime = workspace / "runtime"
                runtime.mkdir()
                store = ProfileStore(workspace)
                old = store.add("profile-a", wireguard_fixture(), "First", "18001")
                if proxy_wanted:
                    (runtime / "profile-a.proxy").write_text("PROXY_PORT=18001\n", encoding="ascii")
                with (
                    patch.object(connections.config, "RUNTIME_DIR", runtime),
                    self.assertRaisesRegex(VpnError, "dipulihkan"),
                ):
                    connections.replace_config(store, old, wireguard_fixture(2), lambda *_: True)
                self.assertEqual(store.get("profile-a"), old)
                self.assertEqual(
                    [call.kwargs["start_proxy"] for call in start.call_args_list],
                    [proxy_wanted, proxy_wanted],
                )
