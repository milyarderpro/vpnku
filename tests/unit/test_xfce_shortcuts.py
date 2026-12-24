import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vpn_manager.linux import desktop_apps, xfce_shortcuts


class ShortcutTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "HOME": str(home),
                    "XDG_DATA_HOME": str(home / "data"),
                    "XDG_CONFIG_HOME": str(home / "config"),
                },
            )
        )
        self.desktop = home / "Meja"
        self.panel = home / "config/xfce4/panel/launcher-12"
        self.desktop.mkdir()
        self.panel.mkdir(parents=True)
        (home / "config/user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/Meja"\n')
        self.source = home / "editor.desktop"
        self.text = (
            "[Desktop Entry]\r\nName=Editor\r\nType=Application\r\n"
            'Icon=user-icon\r\nExec=/usr/bin/true "fixed arg" %U\r\n'
        )
        self.source.write_text(self.text)
        self.app = desktop_apps.Entry(
            self.source.name, self.source, self.text, {"Exec": '/usr/bin/true "fixed arg" %U'}
        )
        desktop_apps.publish(self.app)

    def test_existing_and_late_copies_preserve_edits_and_mode(self):
        first = self.desktop / "My editor.desktop"
        late = self.panel / "123.desktop"
        first.write_text(self.text)
        first.chmod(0o751)
        xfce_shortcuts.sync()
        self.assertIn(
            b'exclude open editor.desktop -- /usr/bin/true "fixed arg" %U', first.read_bytes()
        )
        self.assertEqual(first.stat().st_mode & 0o777, 0o751)
        first.write_bytes(first.read_bytes().replace(b"user-icon", b"new-icon"))
        late.write_text(self.text)
        xfce_shortcuts.sync()
        self.assertEqual(late.read_bytes().count(b"exclude open"), 1)
        desktop_apps.withdraw(self.app.id)
        xfce_shortcuts.sync(self.app.id)
        self.assertEqual(first.read_bytes(), self.text.replace("user-icon", "new-icon").encode())
        self.assertEqual(late.read_bytes(), self.text.encode())

    def test_custom_exec_and_symlinks_are_untouched(self):
        (self.desktop / self.app.id).symlink_to(self.source)
        custom = self.panel / "custom.desktop"
        custom.write_text(self.text.replace("fixed", "other"))
        xfce_shortcuts.sync()
        self.assertEqual(self.source.read_bytes(), self.text.encode())
        self.assertNotIn(b"exclude open", custom.read_bytes())

    def test_copied_menu_and_changed_command(self):
        copy = self.panel / "menu.desktop"
        copy.write_text(self.app.overlay())
        edited = self.desktop / self.app.id
        edited.write_text(self.text)
        xfce_shortcuts.sync()
        edited.write_text(self.text.replace("fixed", "other"))
        desktop_apps.withdraw(self.app.id)
        xfce_shortcuts.sync(self.app.id)
        self.assertNotIn("exclude open", copy.read_text())
        self.assertEqual(edited.read_bytes(), self.text.replace("fixed", "other").encode())
