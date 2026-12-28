"""Automatic public replies while a managed Direct session is running."""

import tempfile
import unittest
from ipaddress import ip_interface
from pathlib import Path
from unittest.mock import patch

from vpn_manager import config
from vpn_manager.errors import VpnError
from vpn_manager.linux import direct, main_guard, main_network, namespace, systemd
from vpn_manager.services import exclusions, public_admin


class DirectBindingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "RUNTIME_DIR", self.root))
        self.enterContext(patch.object(namespace, "NETNS_DIR", self.root))
        self.enterContext(patch.object(main_guard, "require_uplink_rp_filter"))
        self.active = self.enterContext(
            patch.object(systemd, "service_state", return_value="active")
        )
        self.guard = main_guard.Guard(
            ("ens3",),
            (("ens3", "10.0.2.0/24"),),
            False,
            False,
            track_public_admin=True,
            public_access_mode="automatic",
            public_bindings=(("ens3", "10.0.2.15"),),
        )
        self.routes = [
            {"dst": "default", "dev": "ens3", "gateway": "10.0.2.2"},
            {"dst": "10.0.2.0/24", "dev": "ens3", "protocol": "kernel"},
        ]
        self.address = {"family": "inet", "scope": "global", "local": "10.0.2.15"}
        self.links = {"ens3": {"ifname": "ens3", "addr_info": [self.address]}}
        self.enterContext(patch.object(main_network, "rows", side_effect=self.rows))
        self.name = "vpd" + "a" * 12

    def rows(self, args):
        if "route" in args:
            return self.routes
        return [self.links[args[-1]]]

    def add_session(self, name, installed=False):
        alias = "vpn-manager-" + "a" * 32
        path = self.root / name
        path.touch()
        config.write_json(
            self.root / (name + ".json"), {"alias": alias, "namespace": path.stat().st_ino}
        )
        if installed:
            config.write_json(self.root / (name + ".app.json"), {"target": "example.desktop"})
            gateway, _ = direct.app_addresses(name)
        else:
            config.write_json(self.root / "direct.json", {"name": name, "target": "chrome"})
            gateway = direct.GATEWAY
        self.links[name] = {
            "ifname": name,
            "ifalias": alias,
            "flags": ["UP"],
            "linkinfo": {"info_kind": "veth"},
        }
        self.routes.append(
            {
                "dst": str(ip_interface(gateway + "/30").network),
                "dev": name,
                "protocol": "kernel",
                "scope": "link",
                "prefsrc": gateway,
                "flags": [],
            }
        )

    def verify(self):
        public_admin.verify_path(exclusions.policy(self.guard, exclusions.Rules()))

    def test_verified_direct_and_installed_sessions_keep_original_binding(self):
        self.verify()
        self.add_session(self.name)
        self.verify()
        self.add_session("vpd001" + "b" * 9, installed=True)
        self.add_session("vpd002" + "c" * 9, installed=True)
        self.verify()

    def test_refuse_unowned_inactive_or_replaced_links(self):
        self.add_session(self.name)
        with self.assertRaises(VpnError):
            public_admin.verify_path(self.guard)
        for override in (
            {"ifalias": "other"},
            {"linkinfo": {"info_kind": "bridge"}},
            {"flags": []},
            {"linkinfo": None},
        ):
            with (
                self.subTest(override=override),
                patch.dict(self.links[self.name], override),
                self.assertRaises(VpnError),
            ):
                self.verify()
        self.active.return_value = "inactive"
        with self.assertRaises(VpnError):
            self.verify()
        self.active.return_value = "active"
        (self.root / self.name).unlink()
        with self.assertRaises(VpnError):
            self.verify()

    def test_refuse_forged_routes_and_ambiguous_paths(self):
        self.add_session(self.name)
        route = self.routes[-1]
        for override in (
            {"dev": "vpd" + "f" * 12},
            {"dst": "8.8.8.0/24"},
            {"protocol": "static"},
            {"scope": "global"},
            {"prefsrc": direct.PEER},
            {"gateway": direct.PEER},
            {"nhid": 2},
            {"flags": ["linkdown"]},
        ):
            with (
                self.subTest(override=override),
                patch.dict(route, override),
                self.assertRaises(VpnError),
            ):
                self.verify()
        for extra in (
            route,
            {"dst": direct.PEER + "/32", "dev": "ens3"},
            {"dst": "8.8.8.0/24", "dev": self.name},
            {"dst": "172.20.0.0/16", "dev": "docker1", "protocol": "kernel"},
            dict(self.routes[0]),
        ):
            self.routes.append(extra)
            with self.subTest(extra=extra), self.assertRaises(VpnError):
                self.verify()
            self.routes.pop()
        self.routes.pop()
        with self.assertRaises(VpnError):
            self.verify()

    def test_uplink_revalidation_still_required(self):
        self.add_session(self.name)
        for override in ({"dev": "ens4"}, {"gateway": "192.0.2.1"}):
            with patch.dict(self.routes[0], override), self.assertRaises(VpnError):
                self.verify()
        self.address["local"] = "10.0.2.16"
        with self.assertRaisesRegex(VpnError, "addresses changed"):
            self.verify()
