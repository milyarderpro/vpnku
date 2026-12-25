import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager.errors import VpnError
from vpn_manager.linux import namespace
from vpn_manager.wg_config import parse_wireguard


class NamespaceTests(unittest.TestCase):
    @patch("vpn_manager.linux.namespace.run")
    def test_device_origin_and_firewall_order(self, run):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "namespaces").mkdir()
            (root / "settings").mkdir()
            name = "vpm-profile"
            netns = root / "namespaces"
            with (
                patch.object(namespace, "NETNS_CONFIG_DIR", root / "settings"),
                patch.object(namespace, "NETNS_DIR", netns),
                patch.object(namespace.config, "RUNTIME_DIR", root),
            ):

                def fake_ip(args, **_kwargs):
                    if args == ["ip", "netns", "add", name]:
                        (netns / name).touch()

                run.side_effect = fake_ip
                namespace.create_namespace(
                    name, parse_wireguard(wireguard_fixture()), "203.0.113.8:51820"
                )
                commands = [call.args[0] for call in run.call_args_list]
                add_index = next(
                    i for i, command in enumerate(commands) if command[:3] == ["ip", "link", "add"]
                )
                move_index = commands.index(["ip", "link", "set", "dev", name, "netns", name])
                nft_index = next(i for i, command in enumerate(commands) if "nft" in command)
                route_index = next(i for i, command in enumerate(commands) if "route" in command)
                self.assertLess(add_index, move_index)
                self.assertLess(nft_index, route_index)
                conf = next(call for call in run.call_args_list if "setconf" in call.args[0])
                self.assertNotIn("PrivateKey", " ".join(conf.args[0]))
                self.assertIn(b"PrivateKey", conf.kwargs["data"])

    @patch("vpn_manager.linux.namespace.run")
    def test_setup_failure_cleans_owned_namespace_and_dns(self, run):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            netns = root / "namespaces"
            netns.mkdir()
            name = "vpm-profile"
            with (
                patch.object(namespace, "NETNS_CONFIG_DIR", root / "settings"),
                patch.object(namespace, "NETNS_DIR", netns),
                patch.object(namespace.config, "RUNTIME_DIR", root),
                patch.object(namespace, "_remove_host_device") as remove_host,
            ):

                def fake_ip(args, **_kwargs):
                    if args == ["ip", "netns", "add", name]:
                        (netns / name).touch()
                    if "setconf" in args:
                        raise VpnError("test failure")
                    if args == ["ip", "netns", "delete", name]:
                        (netns / name).unlink()

                run.side_effect = fake_ip
                with self.assertRaises(VpnError):
                    namespace.create_namespace(
                        name, parse_wireguard(wireguard_fixture()), "203.0.113.8:51820"
                    )
                self.assertFalse((root / "settings" / name).exists())
                self.assertFalse((root / (name + ".json")).exists())
                self.assertFalse((netns / name).exists())
                remove_host.assert_called_once()
