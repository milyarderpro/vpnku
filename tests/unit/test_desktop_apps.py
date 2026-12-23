import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vpn_manager.errors import InputError
from vpn_manager.linux import desktop_apps


class DesktopAppsTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.user = root / "user/applications"
        self.system = root / "system/applications"
        self.system.mkdir(parents=True)
        self.enterContext(patch.dict("os.environ", {
            "XDG_DATA_HOME": str(self.user.parent), "XDG_DATA_DIRS": str(self.system.parent),
        }))

    def entry(self, name, extra="", directory=None):
        path = (directory or self.system) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "[Desktop Entry]\nType=Application\nName=Example\nIcon=example\n"
            'Exec=/usr/bin/true "quoted argument" %U\n' + extra,
        )
        return path

    def test_xdg_override_preserves_exec_and_original(self):
        original = self.entry("suite/example.desktop", "Actions=New;\n\n"
                              "[Desktop Action New]\nExec=/usr/bin/false\n")
        saved = original.read_bytes()
        app = desktop_apps.select("suite-example.desktop")
        desktop_apps.publish(app)
        override = self.user / app.id
        text = override.read_text()
        self.assertIn('exclude open suite-example.desktop -- /usr/bin/true "quoted argument" %U', text)
        self.assertNotIn("Desktop Action", text)
        self.assertEqual(original.read_bytes(), saved)
        self.assertEqual(desktop_apps.select(app.id), app)
        desktop_apps.withdraw(app.id)
        self.assertFalse(override.exists())
        self.assertEqual(original.read_bytes(), saved)

    def test_custom_user_entry_is_never_overwritten_or_removed(self):
        self.entry("example.desktop")
        custom = self.entry("example.desktop", directory=self.user)
        data = custom.read_bytes()
        with self.assertRaises(InputError):
            desktop_apps.select("example.desktop")
        desktop_apps.withdraw("example.desktop")
        self.assertEqual(custom.read_bytes(), data)

    def test_discovery_reports_broker_and_honors_hidden_override(self):
        self.entry("app.desktop", "DBusActivatable=true\n")
        self.entry("hidden.desktop")
        self.entry("hidden.desktop", "Hidden=true\n", self.user)
        self.assertEqual(desktop_apps.list_apps(), [
            {"id": "app.desktop", "name": "Example", "unavailable": "D-Bus activation"},
        ])
