"""Exercise real Gum on a pseudo-terminal when the binary is available."""

import errno
import fcntl
import os
import pty
import re
import select
import shutil
import signal
import struct
import sys
import termios
import time
import unittest
from pathlib import Path
from types import TracebackType
from typing import Self

ANSI = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*[@-~]|[=>78])")


class GumSession:
    def __init__(self, program: str) -> None:
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                dimensions = struct.pack("HHHH", 30, 90, 0, 0)
                fcntl.ioctl(0, termios.TIOCSWINSZ, dimensions)
                env = dict(os.environ, TERM="xterm-256color", COLUMNS="90", LINES="30")
                os.execve(sys.executable, [sys.executable, "-B", "-c", program], env)
            finally:
                os._exit(1)
        self.transcript = bytearray()
        self.cursor = 0

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        os.close(self.fd)
        pid, _ = os.waitpid(self.pid, os.WNOHANG)
        if not pid:
            os.kill(self.pid, signal.SIGKILL)
            os.waitpid(self.pid, 0)

    def send(self, value: bytes) -> None:
        os.write(self.fd, value)

    def expect(self, marker: bytes) -> bytes:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            data = ANSI.sub(b"", self.transcript)[self.cursor :]
            if marker in data:
                end = data.index(marker) + len(marker)
                self.cursor += end
                return data[:end]
            if select.select([self.fd], [], [], max(0, deadline - time.monotonic()))[0]:
                try:
                    self.transcript.extend(os.read(self.fd, 65536))
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    break
        raise AssertionError(f"Terminal marker missing: {marker!r}")


class ProgressTests(unittest.TestCase):
    def test_progress_is_delayed_and_stops_before_return_or_error(self):
        with GumSession("""
import time
from vpn_manager.menu_terminal import Terminal
ui = Terminal("unused")
with ui.progress("FAST"):
    pass
print("FIRST_DONE")
try:
    with ui.progress("Connecting vpn05…"):
        time.sleep(1.65)
        raise KeyboardInterrupt
except KeyboardInterrupt:
    print("RESTORED")
time.sleep(0.2)
print("DONE")
""") as session:
            session.expect(b"FIRST_DONE")
            self.assertNotIn(b"FAST", session.transcript)
            session.expect(b"Connecting vpn05")
            session.expect(b"Waiting for VPN Manager")
            session.expect(b"RESTORED")
            session.expect(b"DONE")
            before, after = session.transcript.split(b"RESTORED")
            self.assertIn("⠙".encode(), before)
            self.assertTrue(before.endswith(b"\x1b[?25h"))
            self.assertNotIn(b"\x1b", after)


@unittest.skipUnless(shutil.which("gum"), "Gum 0.17+ is required for real terminal tests")
class GumTerminalTests(unittest.TestCase):
    def test_profile_back_and_escape_preserve_dashboard_selection(self):
        with GumSession(f"""
import sys
sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
from test_menu import demo_profile, demo_report
from vpn_manager.menu import Menu
from vpn_manager.menu_terminal import Terminal

calls = []
def route(options, args):
    calls.append(tuple(args))
    assert args == ["status"]
    return demo_report(), 0

def admin(args, data):
    calls.append(tuple(args))
    assert args == ["menu-data", "profile", "info", "vpn01"]
    return demo_profile("vpn01"), 0

ui = Terminal.open(no_color=True)
with ui.screen():
    assert Menu(ui, route, admin, lambda path: b"").run() == 0
assert len(calls) == 3
print("DONE")
""") as session:
            session.expect("› vpnmain".encode())
            session.send(b"\x1b[B")
            session.expect("› vpn01".encode())
            session.send(b"\r")
            session.expect("› View details".encode())
            session.send(b"\x1b")
            session.expect("› vpn01".encode())
            session.send(b"\r")
            session.expect("› View details".encode())
            session.send(b"\x1b[B" * 9)
            session.expect("› Back".encode())
            session.send(b"\r")
            session.expect("› vpn01".encode())
            session.send(b"\x1b")
            session.expect(b"DONE")

    def test_disconnect_returns_directly_to_offline_and_enter_cannot_connect(self):
        with GumSession(f"""
import sys
sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
from test_menu import demo_profile, demo_report
from vpn_manager.menu import Menu
from vpn_manager.menu_terminal import Terminal

original = demo_profile("vpn01")
offline = dict(original, state="inactive", tunnel_unit="inactive", tunnel_link="down",
               proxy_unit="inactive", public_ip=None, desired_up=False, route_protected=False,
               is_connected=False, checked_at="2026-12-25T10:00:00+00:00", reasons=["tunnel_inactive"])
calls = []
def route(options, args):
    calls.append(tuple(args))
    assert args == ["status"]
    return demo_report(), 0

def admin(args, data):
    calls.append(tuple(args))
    action = args[2]
    assert action in ("info", "down"), args
    return (offline if action == "down" else original), 0

ui = Terminal.open(no_color=True)
with ui.screen():
    assert Menu(ui, route, admin, lambda path: b"").run() == 0
assert [args[2] if len(args) > 1 else args[0] for args in calls] == ["status", "info", "down", "info"]
print("DONE")
""") as session:
            session.expect("› vpnmain".encode())
            session.send(b"\x1b[B")
            session.expect("› vpn01".encode())
            session.send(b"\r")
            session.expect("› View details".encode())
            session.send(b"\x1b[B")
            session.expect("› Disconnect · closes sessions".encode())
            session.send(b"\r")
            session.expect("vpn01 · US LTM  ·  Offline".encode())
            session.expect(b"Disconnected")
            session.expect("› View details".encode())
            session.send(b"\r\r\r")
            session.expect(b"DETAILS")
            session.expect("› Next page".encode())
            session.send(b"\r")
            session.expect("› Previous page".encode())
            session.send(b"\x1b")
            session.expect("› View details".encode())
            session.send(b"\x1b")
            session.expect("› vpn01".encode())
            session.send(b"\x1b")
            session.expect(b"DONE")
            self.assertEqual(session.transcript.count(b"Disconnected"), 1)
            self.assertNotIn(b"Esc Cancel", session.transcript)

    def test_recover_shows_cancel_in_a_real_gum_terminal(self):
        with GumSession(f"""
import sys
sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
from test_menu import demo_profile, demo_report
from vpn_manager.menu import Menu
from vpn_manager.menu_terminal import Terminal

report = demo_report()
report["profiles"][0]["replacement_pending"] = True
row = dict(demo_profile("vpn01"), replacement_pending=True)
def route(options, args):
    assert args == ["status"]
    return report, 0

def admin(args, data):
    assert args == ["menu-data", "profile", "info", "vpn01"], args
    return row, 0

ui = Terminal.open(no_color=True)
with ui.screen():
    assert Menu(ui, route, admin, lambda path: b"").run() == 0
print("DONE")
""") as session:
            session.expect("› vpnmain".encode())
            session.send(b"\x1b[B")
            session.expect("› vpn01".encode())
            session.send(b"\r")
            session.expect(b"Configuration recovery pending.")
            session.expect("› View details".encode())
            session.send(b"\x1b[B")
            session.expect("› Recover profile".encode())
            session.send(b"\r")
            session.expect("› Cancel".encode())
            session.send(b"\r")
            session.expect("› View details".encode())
            session.send(b"\x1b")
            session.expect("› vpn01".encode())
            session.send(b"\x1b")
            session.expect(b"DONE")

    def test_diagnostics_proxy_report_is_visible_and_returns_to_menu(self):
        with GumSession("""
from vpn_manager.menu_diagnostics import diagnostics
from vpn_manager.menu_terminal import Terminal
ui = Terminal.open(no_color=True)
def request(*args):
    assert args == ("proxy", "list")
    return {"profiles": [{"profile": "demo", "proxy": "socks5://127.0.0.1:1084",
                          "proxy_unit": "active"}]}
with ui.screen():
    diagnostics(ui, request, {}, lambda row, main: {})
print("DONE")
""") as session:
            session.expect(b"View logs")
            session.send(b"\x1b[B" * 4)
            session.expect("› Proxy list".encode())
            session.send(b"\r")
            session.expect(b"127.0.0.1:1084")
            session.expect("› Back".encode())
            session.send(b"\r")
            session.expect(b"Check VPN health")
            session.send(b"\x1b")
            session.expect(b"DONE")

    def test_hidden_input_and_back_key_on_real_gum(self):
        with GumSession("""
import termios
from vpn_manager.menu_keys import select_key
from vpn_manager.menu_terminal import Terminal
ui = Terminal.open(no_color=True)
secret = ui.secret("PRIVATE KEY")
assert secret == "simulated-input"
assert termios.tcgetattr(0)[3] & termios.ECHO
key = {"name": "Back", "public_key": "demo-key-id", "profiles": []}
request = lambda *args: {"keys": [key]}
result = select_key(ui, request, set(), heading="SELECT PRIVATE KEY")
assert result == ("saved", key)
print("SELECTED_KEY")
""") as session:
            session.expect(b"Esc Cancel")
            session.expect(b">")
            session.send(b"simulated-input\r")
            session.expect(b"0 profiles / 0 active")
            session.send(b"\r")
            session.expect(b"SELECTED_KEY")
            self.assertNotIn(b"simulated-input", session.transcript)

    def test_escape_cancels_hidden_input_and_restores_echo(self):
        with GumSession("""
import termios
from vpn_manager.menu_terminal import Terminal
ui = Terminal.open(no_color=True)
assert ui.secret("PRIVATE KEY") is None
assert termios.tcgetattr(0)[3] & termios.ECHO
print("CANCELLED")
""") as session:
            session.expect(b"Esc Cancel")
            session.expect(b">")
            session.send(b"\x1b")
            session.expect(b"CANCELLED")

    def test_direct_save_and_restore_on_real_gum(self):
        for down, expected in ((b"", "rollback"), (b"\x1b[B", "confirm")):
            with (
                self.subTest(expected=expected),
                GumSession(f"""
import time
from vpn_manager.menu_access import decide
from vpn_manager.menu_terminal import Terminal
ui = Terminal.open(no_color=True)
identity = "ab" * 16

def request(action, transaction_id):
    assert (action, transaction_id) == ({expected!r}, identity)
    return {{"transaction_state": "confirmed" if action == "confirm" else "rolled_back"}}

decide(ui, request, {{"transaction_id": identity, "deadline_ns": time.monotonic_ns() + 20_000_000_000}},
       subject="Direct rules", instructions="Check the affected connection before saving.")
print("DECIDED")
""") as session,
            ):
                session.expect(b"\xe2\x80\xba Restore")
                session.send(down + b"\r")
                session.expect(
                    b"Direct rules saved" if expected == "confirm" else b"Direct rules restored"
                )
                session.expect(b"\xe2\x80\xba Back")
                session.send(b"\r")
                session.expect(b"DECIDED")
                self.assertIn(b"Save window:", session.transcript)
