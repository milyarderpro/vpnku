"""Offline checks. Never invoke sudo, the package manager or a real installer."""

import hashlib
import io
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = (ROOT / "docs/install.sh").read_text()
FETCH = BOOTSTRAP.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.data = self.archive()
        self.asset = {"name": "vpn-manager.zip", "digest": self.digest()}
        self.release = {
            "tag_name": "v1.0.0",
            "draft": False,
            "prerelease": False,
            "assets": [self.asset],
        }

    def archive(self, extra=None, omit=None):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as package:
            manifest = "scripts/release-files.txt"
            for name in [manifest, *(ROOT / manifest).read_text().splitlines()]:
                if name != omit:
                    package.write(ROOT / name, name)
            if extra:
                package.writestr(extra, "invalid")
        return output.getvalue()

    def digest(self):
        return "sha256:" + hashlib.sha256(self.data).hexdigest()

    def fetch(self):
        import contextlib

        with (
            contextlib.chdir(self.work),
            patch(
                "subprocess.check_output", side_effect=[json.dumps(self.release), self.data]
            ) as curl,
        ):
            # The local bootstrap script is tested with downloads mocked.
            exec(compile(FETCH, "docs/install.sh", "exec"), {})  # noqa: S102
        return curl

    def test_verified_package(self):
        curl = self.fetch()
        self.assertEqual((self.work / "RELEASE").read_text(), "v1.0.0\n")
        self.assertEqual((self.work / "docs/install.sh").read_text(), BOOTSTRAP)
        self.assertEqual(
            curl.call_args.args[0][-1],
            "https://github.com/milyarderpro/vpnku/releases/download/v1.0.0/vpn-manager.zip",
        )

    def test_tampered_or_missing_digest(self):
        for digest in ("sha256:" + "0" * 64, None):
            self.asset["digest"] = digest
            with self.assertRaises(SystemExit):
                self.fetch()
            self.assertFalse(list(self.work.iterdir()))

    def test_incomplete_release_with_matching_digest(self):
        for name in (
            "scripts/vpn-manager-worker",
            "scripts/vpn-manager-admin",
            "systemd/vpn-manager-recovery-boot.service",
            "src/vpn_manager/config.py",
        ):
            with self.subTest(name=name):
                self.data = self.archive(omit=name)
                self.asset["digest"] = self.digest()
                with self.assertRaises(SystemExit):
                    self.fetch()
                self.assertFalse(list(self.work.iterdir()))

    def test_manifest_covers_runtime(self):
        files = {"docs/install.sh"}
        for pattern in ("scripts/*", "src/vpn_manager/**/*.py", "systemd/*"):
            files.update(p.relative_to(ROOT).as_posix() for p in ROOT.glob(pattern) if p.is_file())
        files.remove("scripts/release-files.txt")
        self.assertEqual(files, set((ROOT / "scripts/release-files.txt").read_text().splitlines()))

    def test_unsafe_archive(self):
        self.data = self.archive("scripts/../other")
        self.asset["digest"] = self.digest()
        with self.assertRaises(SystemExit):
            self.fetch()
        self.assertFalse(list(self.work.iterdir()))

    def test_no_release_or_prerelease(self):
        for release in ({}, dict(self.release, prerelease=True), dict(self.release, draft=True)):
            self.release = release
            with self.assertRaises(SystemExit):
                self.fetch()
            self.assertFalse(list(self.work.iterdir()))

    def test_cli_controls(self):
        wrapper = (ROOT / "scripts/vpn").read_text()
        for action, answer, expected in (
            ("uninstall", "no", None),
            ("uninstall", "YES", "uninstall"),
            ("update", "", "install"),
        ):
            with (
                patch("sys.argv", ["vpn", action]),
                patch("sys.path", []),
                patch("os.geteuid", return_value=1000),
                patch("sys.stdin.isatty", return_value=True),
                patch("builtins.input", return_value=answer),
                patch("os.execv", side_effect=SystemExit) as run,
            ):
                with self.assertRaises(SystemExit):
                    # Run the local wrapper while intercepting installer calls.
                    exec(compile(wrapper, "vpn", "exec"), {})  # noqa: S102
                if expected:
                    run.assert_called_once_with(
                        "/bin/bash", ["bash", f"/usr/local/lib/vpn-manager/{expected}.sh"]
                    )
                else:
                    run.assert_not_called()

    def test_shell_syntax(self):
        subprocess.run(["bash", "-n"], input=BOOTSTRAP, text=True, check=True)
