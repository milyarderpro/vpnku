import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vpn_manager import config
from vpn_manager.errors import InputError
from vpn_manager.linux import desktop_apps


class DesktopAppsTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = root
        self.enterContext(patch.object(config, "STATE_DIR", root))
        self.user = root / "user/applications"
        self.system = root / "system/applications"
        self.system.mkdir(parents=True)
        self.enterContext(patch.object(desktop_apps, "SYSTEM_APP_DIRS", (self.system,)))
        self.enterContext(
            patch.dict(
                "os.environ",
                {
                    "XDG_DATA_HOME": str(self.user.parent),
                    "XDG_DATA_DIRS": str(self.system.parent),
                },
            )
        )

    def entry(self, name, extra="", directory=None):
        path = (directory or self.system) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "[Desktop Entry]\nType=Application\nName=Example\nIcon=example\n"
            'Exec=/usr/bin/true "quoted argument" %U\n' + extra,
        )
        return path

    def test_xdg_override_preserves_exec_and_original(self):
        original = self.entry(
            "suite/example.desktop", "Actions=New;\n\n[Desktop Action New]\nExec=/usr/bin/false\n"
        )
        saved = original.read_bytes()
        app = desktop_apps.select("suite-example.desktop")
        desktop_apps.publish(app)
        override = self.user / app.id
        text = override.read_text()
        self.assertIn(
            'exclude open suite-example.desktop -- /usr/bin/true "quoted argument" %U', text
        )
        self.assertNotIn("Desktop Action", text)
        self.assertEqual(original.read_bytes(), saved)
        self.assertEqual(desktop_apps.select(app.id), app)
        desktop_apps.withdraw(app.id)
        self.assertFalse(override.exists())
        self.assertEqual(original.read_bytes(), saved)

    def test_standard_fields_allow_safe_targets_and_keep_fixed_arguments(self):
        source = self.entry("app.desktop")
        entry = desktop_apps.Entry(
            "app.desktop",
            source,
            "",
            {
                "Exec": '/usr/bin/true "fixed value" %i %c %U 100%%',
                "Icon": "example",
                "Name": "Example",
                "Name[id]": "Contoh",
            },
        )
        prefix = ["/usr/bin/true", "fixed value", "--icon", "example", "Contoh"]
        for targets in ([], ["/tmp/a file", "https://example.test/a", "file:///tmp/a%20file"]):
            self.assertEqual(
                entry.validate_command([*prefix, *targets, "100%"]),
                [*prefix, *targets, "100%"],
            )
        for target in ("--extra", "javascript:alert(1)", "relative/file"):
            with self.subTest(target=target), self.assertRaises(InputError):
                entry.validate_command([*prefix, target, "100%"])

    def test_file_field_accepts_one_absolute_path_without_options(self):
        source = self.entry("app.desktop")
        entry = desktop_apps.Entry("app.desktop", source, "", {"Exec": "/usr/bin/true %f"})
        self.assertEqual(
            entry.validate_command(["/usr/bin/true", "/tmp/report"]),
            [
                "/usr/bin/true",
                "/tmp/report",
            ],
        )
        with self.assertRaises(InputError):
            entry.validate_command(["/usr/bin/true", "/tmp/a", "/tmp/b"])
        with self.assertRaises(InputError):
            entry.validate_command(["/usr/bin/true", "https://example.test/"])

    def test_custom_user_entry_is_never_overwritten_or_removed(self):
        self.entry("example.desktop")
        custom = self.entry("example.desktop", directory=self.user)
        data = custom.read_bytes()
        with self.assertRaises(InputError):
            desktop_apps.select("example.desktop")
        desktop_apps.withdraw("example.desktop")
        self.assertEqual(custom.read_bytes(), data)

    def test_remaining_launchers_include_registered_and_legacy_locations(self):
        desktop = self.entry("app.desktop")
        app = desktop_apps.select("app.desktop")
        desktop_apps.remember_launcher(str(self.user), app.id)
        desktop_apps.publish(app)
        self.assertEqual(desktop_apps.remaining_launcher(self.home, ""), app.id)
        desktop_apps.withdraw(app.id)
        self.assertIsNone(desktop_apps.remaining_launcher(self.home, ""))

        legacy = self.home / ".local/share/applications" / app.id
        legacy.parent.mkdir(parents=True)
        legacy.write_text(app.overlay().removeprefix(app.overlay().partition("\n")[0] + "\n"))
        self.assertEqual(desktop_apps.remaining_launcher(self.home, ""), app.id)
        self.assertTrue(legacy.exists())
        self.assertTrue(desktop.exists())

    def test_discovery_reports_broker_and_honors_hidden_override(self):
        self.entry("app.desktop", "DBusActivatable=true\n")
        self.entry("hidden.desktop")
        self.entry("hidden.desktop", "Hidden=true\n", self.user)
        self.assertEqual(
            desktop_apps.list_apps(),
            [
                {"id": "app.desktop", "name": "Example", "unavailable": "D-Bus activation"},
            ],
        )
