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
from base64 import b64encode
from pathlib import Path
from types import TracebackType
from typing import Self

ANSI = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*[@-~]|[=>78])")


class GumSession:
    def __init__(self, program: str, *, width: int = 90, height: int = 30) -> None:
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                dimensions = struct.pack("HHHH", height, width, 0, 0)
                fcntl.ioctl(0, termios.TIOCSWINSZ, dimensions)
                env = dict(os.environ, TERM="xterm-256color", COLUMNS=str(width), LINES=str(height))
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
    def test_narrow_profile_connect_schedule_and_auto_resolve(self):
        with GumSession(
            f"""
import sys
sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
from test_menu import demo_profile, demo_report
from vpn_manager.menu import Menu
from vpn_manager.menu_terminal import Terminal

config = demo_profile("vpn02")
report = demo_report()
writes = []
def admin(args, data):
    action = args[2]
    if action == "info":
        return dict(config), 0
    if action == "inspect":
        return dict(config, health=dict(config)), 0
    writes.append(args[2:])
    if action == "up":
        config.update(state="healthy", checked_at="later", tunnel_unit="active", tunnel_link="up",
                      desired_up=True, is_connected=True, public_ip="192.0.2.12",dns_check="passed")
    elif action == "schedule":
        config["scheduled_reconnect"].update(interval_seconds=21600,status="scheduled")
    elif action == "auto-resolve-duplicate-ip":
        config["auto_resolve_duplicate_ip"].update(enabled=True,status="checking")
    return dict(config), 0
ui = Terminal.open(no_color=True)
with ui.screen():
    menu = Menu(ui, None, admin, None)
    menu.report = report
    menu.open_profile("vpn02")
assert writes == [["up","vpn02"],["schedule","vpn02","6h"],
                  ["auto-resolve-duplicate-ip","vpn02","on","--apply"]], writes
print("DONE")
""",
            width=36,
            height=12,
        ) as session:
            session.expect("› Status".encode())
            session.send(b"\x1b[B")
            session.expect("› Connect".encode())
            session.send(b"\r")
            session.expect(b"Connected")
            session.expect("› Status".encode())
            session.send(b"\x1b[B" * 5)
            session.expect("› Schedule".encode())
            session.send(b"\r")
            session.expect(b"can interrupt")
            session.expect("› Off".encode())
            session.send(b"\x1b[B" * 4)
            session.expect("› 6 hours".encode())
            session.send(b"\r")
            session.expect(b"Schedule saved")
            session.expect("› Schedule      6h".encode())
            session.send(b"\x1b[B")
            session.expect("› Auto Resolve  Off".encode())
            session.send(b"\r")
            session.expect(b"be interrupted")
            session.expect("› Cancel".encode())
            session.send(b"\x1b[B")
            session.expect("› Turn On".encode())
            session.send(b"\r")
            session.expect("› Auto Resolve  On · Checking".encode())
            session.send(b"\x1b")
            session.expect(b"DONE")

    def test_schedule_custom_interval_warns_and_saves_once(self):
        with GumSession("""
from vpn_manager.menu_profile import reconnect_schedule
from vpn_manager.menu_terminal import Terminal

calls = []
def request(*args):
    assert args == ("menu-data", "main", "schedule", "vpnmain", "status")
    return {"reconnect": "monitoring", "reconnect_next_retry": None,
            "scheduled_reconnect": {"interval_seconds": 0, "status": "off", "next_at": None,
                                    "before_ip": None, "after_ip": None}}

ui = Terminal.open(no_color=True)
with ui.screen():
    result = reconnect_schedule(ui, lambda *args: calls.append(args), "vpnmain", "main", request("menu-data","main","schedule","vpnmain","status"))
assert result == "Schedule saved"
assert calls == [("menu-data", "main", "schedule", "vpnmain", "7m")]
print("DONE")
""") as session:
            session.expect("› Off".encode())
            session.send(b"\x1b[B" * 7)
            session.expect("› Custom interval".encode())
            session.send(b"\r")
            session.expect(b"> ")
            session.send(b"7m")
            session.expect(b"> 7m")
            session.send(b"\r")
            session.expect(b"can interrupt active sessions")
            session.expect("› Cancel".encode())
            session.send(b"\x1b[B")
            session.expect("› Save".encode())
            session.send(b"\r")
            session.expect(b"DONE")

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
            session.expect("› Status".encode())
            session.send(b"\x1b")
            session.expect("› vpn01".encode())
            session.send(b"\r")
            session.expect("› Status".encode())
            session.send(b"\x1b[B" * 11)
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
            session.expect("› Status".encode())
            session.send(b"\x1b[B")
            session.expect("› Disconnect · closes sessions".encode())
            session.send(b"\r")
            session.expect("vpn01 · US LTM  ·  Offline".encode())
            session.expect(b"Disconnected")
            session.expect("› Status".encode())
            session.send(b"\r\r\r")
            session.expect(b"DETAILS")
            session.expect("› Next page".encode())
            session.send(b"\r")
            session.expect("› Previous page".encode())
            session.send(b"\x1b")
            session.expect("› Status".encode())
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
            session.expect("› Status".encode())
            session.send(b"\x1b[B")
            session.expect("› Recover profile".encode())
            session.send(b"\r")
            session.expect("› Cancel".encode())
            session.send(b"\r")
            session.expect("› Status".encode())
            session.send(b"\x1b")
            session.expect("› vpn01".encode())
            session.send(b"\x1b")
            session.expect(b"DONE")

    def test_import_review_and_escape_keep_file_and_folder_focus(self):
        with GumSession(f"""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
from test_profiles import wireguard_fixture
from vpn_manager.menu_import import import_profile
from vpn_manager.menu_terminal import Terminal

config = wireguard_fixture(endpoint="demo.example:51820")
preview = dict(profile="vpn01", label="demo", proxy_port=1081, key_name="demo",
               client_public_key="simulated-public-id", endpoint="demo.example:51820")
writes = []
reads = []
def request(*args, data=None):
    if args == ("list", "--json"):
        return {{"profiles": []}}
    assert args == ("menu-data", "import-preview", "import", "-", "vpn01", "--label=demo", "--port=1081")
    assert data == config
    return preview

def change(*args, data=None):
    assert data == config
    writes.append(args)
    return {{"profile": "vpn01"}}

with TemporaryDirectory() as root:
    folder = Path(root) / "VPN-Manager" / "configs" / "region"
    folder.mkdir(parents=True)
    file = folder / "demo.conf"
    file.touch()
    def read(path):
        reads.append(path)
        assert path == str(file)
        return config

    ui = Terminal.open(no_color=True)
    with patch("vpn_manager.menu_profile.Path.home", return_value=Path(root)), ui.screen():
        assert import_profile(ui, request, change, read, set()) == "vpn01"
        ui.draw("DASHBOARD")
assert reads == [str(file), str(file)]
assert writes == [
    ("menu-data", "import-save", "simulated-public-id", "demo",
     "import", "-", "vpn01", "--label=demo", "--port=1081")
]
print("DONE")
""") as session:
            session.expect("› ../".encode())
            session.send(b"\x1b[B" * 3)
            session.expect("› Folder  region".encode())
            session.send(b"\r")
            session.expect("› ../".encode())
            session.send(b"\x1b[B" * 3)
            session.expect("› File    demo.conf".encode())
            session.send(b"\r")
            session.expect(b"REVIEW & SAVE")
            session.expect("› Cancel".encode())
            session.send(b"\x1b")
            session.expect("› File    demo.conf".encode())
            session.send(b"\x1b")
            session.expect("› Folder  region".encode())
            session.send(b"\r")
            session.expect("› ../".encode())
            session.send(b"\x1b[B" * 3)
            session.expect("› File    demo.conf".encode())
            session.send(b"\r")
            session.expect(b"REVIEW & SAVE")
            session.expect("› Cancel".encode())
            session.send(b"\x1b[B" * 4)
            session.expect("› Save".encode())
            session.send(b"\r")
            session.expect(b"Profile saved")
            session.expect(b"DONE")
            self.assertNotIn(b"PROFILE SETTINGS", session.transcript)

    def test_save_and_connect_failure_returns_to_new_dashboard_row(self):
        with GumSession(f"""
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
from test_profiles import wireguard_fixture
from test_menu import demo_report, demo_profile
from vpn_manager.menu import Menu
from vpn_manager.menu_terminal import Terminal

report = demo_report()
saved = dict(demo_profile("vpn02"), profile="vpn03",label="demo",proxy_port=1082)
writes = []
def route(options,args):
    if args == ["list","--json"]:
        return report, 0
    assert args == ["status"]
    return report, 0

def admin(args,data):
    if args[1] == "import-preview":
        return dict(saved, client_public_key="demo-id"), 0
    writes.append(args[1])
    if args[1] == "import-save":
        report["profiles"].append(saved)
        return saved, 0
    assert args == ["menu-data","profile","up","vpn03"]
    return {{"message":"Key in use by vpn01."}}, 4

ui = Terminal.open(no_color=True)
with ui.screen(), patch("vpn_manager.menu_import.ConfigFilePicker") as picker:
    picker.return_value.choose.return_value = Path("demo.conf")
    Menu(ui,route,admin,lambda path:wireguard_fixture()).run()
assert writes == ["import-save","profile"]
print("DONE")
""") as session:
            session.expect("› vpnmain".encode())
            session.send(b"\x1b[B" * 3)
            session.expect("› Import profile".encode())
            session.send(b"\r")
            session.expect("› Cancel".encode())
            session.send(b"\x1b[B" * 5)
            session.expect("› Save & Connect".encode())
            session.send(b"\r")
            session.expect("Profile saved · connection failed".encode())
            session.expect(b"Key in use by vpn01")
            session.expect("› vpn03".encode())
            session.send(b"\x1b")
            session.expect(b"DONE")

    def test_import_cancel_with_new_key_in_pty_leaves_no_profile_or_key(self):
        private_input = b64encode(bytes([1]) * 32)
        with GumSession(rf"""
import sys
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
from test_profiles import wireguard_fixture
from vpn_manager.menu_import import import_profile
from vpn_manager.menu_terminal import Terminal
from vpn_manager.wg_config import parse_wireguard

config = wireguard_fixture(endpoint="demo.example:51820")
config = config.replace(parse_wireguard(config).private_key.encode(), b"")
secret = {private_input!r}
key = dict(name="draft-key", public_key="simulated-public-id", profiles=[])
preview = dict(profile="vpn01", label="demo", proxy_port=1081, key_name=key["name"],
               client_public_key=key["public_key"], endpoint="demo.example:51820")
def request(*args, data=None):
    if args == ("keys", "list"):
        return {{"keys": []}}
    if args == ("list", "--json"):
        return {{"profiles": []}}
    if args == ("menu-data", "key-preview", "keys", "add", "draft-key"):
        assert data == secret + b"\n"
        return {{"key": key, "created": True}}
    assert args[:2] == ("menu-data", "import-preview") and args[-1] == "--new-key=draft-key"
    assert data == secret + b"\n" + config
    return preview

change = Mock()
ui = Terminal.open(no_color=True)
with patch("vpn_manager.menu_import.ConfigFilePicker") as picker, ui.screen():
    picker.return_value.choose.return_value = Path("demo.conf")
    import_profile(ui, request, change, lambda path: config, set())
change.assert_not_called()
print("DONE")
""") as session:
            session.expect("› + Add private key".encode())
            session.send(b"\r")
            session.expect(b"New private key name")
            session.expect(b">")
            session.send(b"draft-key\r")
            session.expect(b"WireGuard private key (hidden)")
            session.expect(b">")
            session.send(private_input + b"\r")
            session.expect(b"REVIEW & SAVE")
            session.expect("› Cancel".encode())
            session.send(b"\r")
            session.expect(b"DONE")
            self.assertNotIn(private_input, session.transcript)

    def test_long_picker_restores_focus_and_moves_to_the_next_choice(self):
        with GumSession("""
from vpn_manager.menu_terminal import Terminal
ui = Terminal.open(no_color=True)
with ui.screen():
    choices = [(str(index), f"demo-file-{index}.conf") for index in range(15)]
    picked = ui.choose(choices, search=True, selected="8")
print("PICKED", picked)
""") as session:
            previous_rows = session.expect("› demo-file-8.conf".encode())
            self.assertIn(b"demo-file-7.conf", previous_rows)
            session.expect(b"demo-file-9.conf")
            session.send(b"\x1b[B")
            session.expect("› demo-file-9.conf".encode())
            session.send(b"\r")
            session.expect(b"PICKED 9")

    def test_search_from_restored_list_starts_empty_and_can_return_to_focus(self):
        with GumSession("""
from vpn_manager.menu_terminal import Terminal
ui = Terminal.open(no_color=True)
with ui.screen():
    choices = [(str(index), f"demo-file-{index}.conf") for index in range(15)]
    picked = ui.choose(choices, search=True, selected="0")
    assert picked == "14"
    ui.draw("RETURN")
    picked = ui.choose(choices, search=True, selected=picked)
print("PICKED", picked)
""") as session:
            session.expect("› demo-file-0.conf".encode())
            session.send(b"\x1b[A")
            session.expect("› Search…".encode())
            session.send(b"\r")
            session.expect(b"> Search")
            session.send(b"\x1b")
            session.expect("› demo-file-0.conf".encode())
            session.send(b"\x1b[A")
            session.expect("› Search…".encode())
            session.send(b"\r")
            session.expect(b"> Search")
            session.send(b"14.conf\r")
            session.expect("› demo-file-14.conf".encode())
            session.send(b"\r")
            session.expect(b"RETURN")
            session.expect("Search… 14.conf".encode())
            session.expect("› demo-file-14.conf".encode())
            session.send(b"\r")
            session.expect(b"PICKED 14")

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
            session.expect("› Proxy list".encode())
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
ui.draw("EXCLUDE")
print("DECIDED")
""") as session,
            ):
                session.expect(b"\xe2\x80\xba Restore")
                session.send(down + b"\r")
                session.expect(
                    b"Direct rules saved" if expected == "confirm" else b"Direct rules restored"
                )
                session.expect(b"DECIDED")
                self.assertIn(b"Save window:", session.transcript)
