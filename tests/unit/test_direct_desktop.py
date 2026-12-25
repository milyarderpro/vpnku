import stat
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from vpn_manager.errors import VpnError
from vpn_manager.linux import direct


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.owner = 1000
        self.cookie = Path("/home/owner/.Xauthority")
        self.files = {
            Path("/tmp/.X11-unix"): SimpleNamespace(st_mode=stat.S_IFDIR | 0o1777, st_uid=0),
            Path("/tmp/.X11-unix/X17"): SimpleNamespace(st_mode=stat.S_IFSOCK | 0o777, st_uid=0),
            self.cookie: SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_uid=self.owner),
            Path("/run/user/1000"): SimpleNamespace(
                st_mode=stat.S_IFDIR | 0o700, st_uid=self.owner
            ),
            Path("/run/user/1000/wayland-3"): SimpleNamespace(
                st_mode=stat.S_IFSOCK | 0o700,
                st_uid=self.owner,
            ),
        }
        self.enterContext(patch.object(Path, "stat", lambda path, **kw: self.metadata(path, **kw)))
        self.enterContext(patch.object(Path, "lstat", lambda path: self.metadata(path)))

    def metadata(self, path, **kwargs):
        if path not in self.files:
            raise FileNotFoundError
        return self.files[path]

    def test_dynamic_local_x11_and_private_cookie(self):
        environment = {"DISPLAY": "unix:17.0", "XAUTHORITY": str(self.cookie)}
        session = direct.desktop(self.owner, environment)
        self.assertIn("DISPLAY=:17.0", session.environment)
        self.assertEqual(session.x11_socket, Path("/tmp/.X11-unix/X17"))
        self.files[self.cookie].st_mode |= 0o044
        with self.assertRaises(VpnError):
            direct.desktop(self.owner, environment)

    def test_reject_forwarded_x11_and_other_users_socket(self):
        environment = {"DISPLAY": "localhost:17.0", "XAUTHORITY": str(self.cookie)}
        with self.assertRaises(VpnError):
            direct.desktop(self.owner, environment)
        environment["DISPLAY"] = ":17.0"
        self.files[Path("/tmp/.X11-unix/X17")].st_uid = 2000
        with self.assertRaises(VpnError):
            direct.desktop(self.owner, environment)

    def test_wayland_selection_and_socket_owner(self):
        environment = {"DISPLAY": ":17", "WAYLAND_DISPLAY": "wayland-3"}
        session = direct.desktop(self.owner, environment)
        self.assertIn("WAYLAND_DISPLAY=wayland-3", session.environment)
        self.assertIsNone(session.x11_socket)
        self.files[Path("/run/user/1000/wayland-3")].st_uid = 2000
        with self.assertRaises(VpnError):
            direct.desktop(self.owner, environment)
