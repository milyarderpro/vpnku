import fcntl
import subprocess
import tempfile
import unittest
from pathlib import Path


class InstallLockTests(unittest.TestCase):
    def test_installer_locks(self):
        script = (Path(__file__).resolve().parents[2] / "scripts/install.sh").read_text()
        block = script[script.index("exec 9>>") : script.index("mkdir -p -m 0700 /etc/vpn-manager")]
        block = (
            block.replace("mkdir -p -m 0700 /var/lib/vpn-manager", "")
            .replace("/run/vpn-manager/", "")
            .replace("/var/lib/vpn-manager/", "")
        )
        with tempfile.TemporaryDirectory() as directory:

            def run(source):
                return subprocess.run(
                    ["bash", "-eu", "-c", source],
                    cwd=directory,
                    capture_output=True,
                    timeout=4,
                    check=False,
                )

            available = run(block)
            self.assertEqual(available.returncode, 0)
            self.assertEqual(available.stderr, b"")
            with (Path(directory) / "changes.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                result = run(block.replace("-w 30", "-w 0.1"))
                self.assertEqual(result.returncode, 4)
                self.assertIn(b"Waiting", result.stderr)
                self.assertIn("-w 30", block)
                with subprocess.Popen(
                    ["bash", "-eu", "-c", block], cwd=directory, stderr=subprocess.PIPE
                ) as proc:
                    self.assertIn(b"Waiting", proc.stderr.readline())
                    fcntl.flock(lock, fcntl.LOCK_UN)
                    self.assertEqual(proc.wait(timeout=4), 0)
            (Path(directory) / "recovery.json").touch()
            self.assertEqual(run(block).returncode, 4)
