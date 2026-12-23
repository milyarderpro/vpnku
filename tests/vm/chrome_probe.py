"""Exercise installed Google Chrome in the disposable VM's owner XRDP session."""

import hashlib
import json
import os
import pwd
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from vpn_manager import config
from vpn_manager.linux import direct, namespace


def wait_for(check, description: str, seconds: int = 15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.25)
    raise AssertionError(description)


class ChromeLab:
    def __init__(self) -> None:
        self.uid = config.owner_uid()
        owner = pwd.getpwuid(self.uid)
        self.home = Path(owner.pw_dir)
        display, authority = (self.home / "lab-desktop").read_text().splitlines()
        assert int(display.removeprefix(":").split(".", 1)[0]) >= 10
        self.owner = [
            "runuser", "-u", owner.pw_name, "--", "env", f"DISPLAY={display}",
            f"XAUTHORITY={authority}", "XDG_SESSION_TYPE=x11",
        ]
        self.profile = self.home / ".config/google-chrome"

    def command(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(
            [*self.owner, *args], check=check, text=True, capture_output=True, timeout=35,
        )

    def vpn(self, *args: str, refusal: str | None = None) -> dict:
        result = self.command("vpn", *args, "--json", check=False)
        if refusal is None:
            assert result.returncode == 0, (args, result.stdout, result.stderr)
        else:
            assert result.returncode != 0 and refusal in (result.stdout + result.stderr), (
                args, result.stdout, result.stderr,
            )
        return json.loads(result.stdout)

    def trust_lab_ca(self) -> None:
        for path in (self.home / ".pki/nssdb", self.home / ".local/share/pki/nssdb"):
            self.command("mkdir", "-p", str(path))
            database = f"sql:{path}"
            self.command("certutil", "-N", "--empty-password", "-d", database)
            self.command(
                "certutil", "-A", "-d", database, "-n", "VPN lab", "-t", "C,,",
                "-i", "/usr/local/share/ca-certificates/lab.crt",
            )

    def window(self, pid: int) -> str:
        return wait_for(
            lambda: next(iter(self.command(
                "xdotool", "search", "--onlyvisible", "--pid", str(pid), check=False,
            ).stdout.splitlines()), None),
            f"No Chrome window on the XRDP display for PID {pid}",
        )

    def visit(self, window: str, host: str, title: str) -> None:
        self.command("xdotool", "windowactivate", "--sync", window)
        self.command("xdotool", "key", "--clearmodifiers", "ctrl+l")
        self.command("xdotool", "type", f"https://{host}.ipify.org/chrome-lab")
        self.command("xdotool", "key", "Return")
        last_title = ""

        def loaded() -> bool:
            nonlocal last_title
            last_title = self.command("xdotool", "getwindowname", window).stdout.strip()
            return title in last_title

        try:
            wait_for(loaded, f"Chrome did not display {title}")
        except AssertionError:
            print(f"Last Chrome title for {host}: {last_title}", flush=True)
            raise
        print(f"PASS Chrome XRDP title: {last_title}", flush=True)

    def close(self, window: str) -> None:
        self.command("xdotool", "windowactivate", "--sync", window)
        self.command("xdotool", "key", "--clearmodifiers", "ctrl+shift+w")

    @contextmanager
    def ordinary(self):
        with subprocess.Popen([
            *self.owner, "google-chrome-stable", "--no-first-run", "--no-default-browser-check",
            "about:blank",
        ], stdout=subprocess.DEVNULL) as chrome:
            try:
                pid = wait_for(self.ordinary_pid, "Ordinary Chrome did not start")
                yield self.window(pid)
            finally:
                try:
                    chrome.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if pid := self.ordinary_pid():
                        os.kill(pid, 15)
                    chrome.terminate()

    def ordinary_pid(self) -> int | None:
        for pid in self.command("pgrep", "-x", "chrome", check=False).stdout.splitlines():
            process = Path("/proc") / pid
            try:
                if (process.stat().st_uid == self.uid
                        and (process / "ns/net").stat().st_ino
                        == Path("/proc/1/ns/net").stat().st_ino
                        and b"--type=" not in (process / "cmdline").read_bytes()):
                    return int(pid)
            except FileNotFoundError:
                continue
        return None

    def verify_proxies(self) -> None:
        for port, address in ((1080, "8.8.8.8"), (1081, "1.1.1.1")):
            response = self.command(
                "curl", "-fsS", "--max-time", "4", "--socks5-hostname", f"127.0.0.1:{port}",
                "https://api.ipify.org/",
            )
            assert response.stdout.strip() == address
        print("PASS both SOCKS5 egress IPs with Chrome Direct active", flush=True)

    def profile_digest(self) -> bytes:
        return hashlib.sha256((self.profile / "Default/Preferences").read_bytes()).digest()


def cleaned(name: str) -> None:
    start = time.monotonic()
    wait_for(
        lambda: not direct.interface() and not namespace.resources_present(name)
        and not Path("/run", name).exists(),
        "Direct namespace or temporary profile remains",
        seconds=45,
    )
    print(f"PASS Direct cleanup after {time.monotonic() - start:.1f}s", flush=True)


def session() -> tuple[str, int, Path]:
    name = direct.interface()
    assert name and direct.running(name)
    unit = f"vpn-manager-{name}.service"
    properties = subprocess.check_output(
        ["systemctl", "show", "-p", "MainPID", "-p", "ControlGroup", unit],
        text=True, timeout=5,
    )
    fields = dict(line.split("=", 1) for line in properties.splitlines())
    pid, group = fields["MainPID"], fields["ControlGroup"]
    assert int(pid) > 0 and group.startswith("/")
    return name, int(pid), Path("/sys/fs/cgroup") / group.lstrip("/") / "cgroup.procs"


def sandboxed(browser: int, processes: Path) -> bool:
    for pid in processes.read_text().splitlines():
        process = Path("/proc") / pid
        try:
            if b"--type=renderer" not in (process / "cmdline").read_bytes():
                continue
            fields = dict(line.split(":", 1) for line in (process / "status").read_text().splitlines())
            if (fields["Seccomp"].strip() == "2" and fields["NoNewPrivs"].strip() == "1"
                    and len(fields["NSpid"].split()) > 1
                    and (process / "ns/net").stat().st_ino
                    != (Path("/proc") / str(browser) / "ns/net").stat().st_ino):
                return True
        except (FileNotFoundError, ProcessLookupError):
            continue
    return False


def verify_direct(lab: ChromeLab) -> tuple[str, str]:
    name, pid, processes = session()
    process = Path("/proc") / str(pid)
    assert process.stat().st_uid == lab.uid
    assert (process / "ns/net").stat().st_ino == Path("/run/netns", name).stat().st_ino
    assert "nameserver 10.0.2.2" in (process / "root/etc/resolv.conf").read_text()
    assert (process / "root/run" / name).stat().st_uid == lab.uid
    assert os.readlink(process / "exe") == "/opt/google/chrome/chrome"
    assert f"--user-data-dir=/run/{name}".encode() in (process / "cmdline").read_bytes().split(b"\0")
    window = lab.window(pid)
    lab.visit(window, "direct", "VPN lab host 9.9.9.9")
    wait_for(lambda: sandboxed(pid, processes), "Chrome renderer sandbox not verified")
    print("PASS Direct Chrome UID, network, resolver and renderer sandbox", flush=True)
    return name, window


def main() -> None:
    assert Path("/var/lib/cloud/data/instance-id").read_text().strip() == "vpn-lab"
    lab = ChromeLab()
    if sys.argv[1] == "blocked":
        lab.vpn("run", "direct", "chrome", refusal="Direct DNS unavailable")
        assert not direct.interface() and not lab.ordinary_pid()
        assert not list(namespace.NETNS_DIR.glob("vpd*"))
        assert not list(Path("/run").glob("vpd*"))
        print("PASS Docker default forwarding blocks Chrome Direct before launch", flush=True)
        return

    print(lab.command("google-chrome-stable", "--version").stdout.strip(), flush=True)
    lab.trust_lab_ca()
    with lab.ordinary() as ordinary:
        lab.visit(ordinary, "normal", "VPN lab primary 8.8.4.4")
        lab.vpn("run", "direct", "chrome", refusal="Close existing browser")
        lab.close(ordinary)
    wait_for(lambda: not lab.ordinary_pid(), "Ordinary Chrome did not close")
    digest = lab.profile_digest()

    before = lab.vpn("exclude", "list")["exclusions"]
    lab.vpn("run", "direct", "chrome")
    name, window = verify_direct(lab)
    lab.close(window)
    cleaned(name)
    assert before == lab.vpn("exclude", "list")["exclusions"]
    assert digest == lab.profile_digest()
    print("PASS one-time launch, normal exit and untouched ordinary profile", flush=True)

    rule = lab.vpn("exclude", "add", "app", "chrome")["exclusions"][-1]
    identifier = str(rule["id"])
    lab.vpn("exclude", "launch", identifier)
    name, direct_window = verify_direct(lab)
    with lab.ordinary() as ordinary:
        lab.visit(ordinary, "parallel", "VPN lab primary 8.8.4.4")
        lab.verify_proxies()
        lab.vpn("down", "primary")
        try:
            result = lab.command(
                "curl", "-fsS", "--max-time", "3", "--noproxy", "*",
                "--resolve", "api.ipify.org:443:93.184.215.14", "https://api.ipify.org/",
                check=False,
            )
            assert result.returncode in (7, 28), result.stdout
            lab.visit(direct_window, "direct-down", "VPN lab host 9.9.9.9")
            lab.verify_proxies()
            print("PASS main kill switch blocks host with Direct and SOCKS5 still online", flush=True)
        finally:
            lab.vpn("up", "primary")
        lab.close(ordinary)
    wait_for(lambda: not lab.ordinary_pid(), "Ordinary Chrome did not close")
    digest = lab.profile_digest()
    lab.vpn("exclude", "disable", identifier)
    cleaned(name)
    lab.vpn("exclude", "launch", identifier, refusal="An enabled app rule is required")
    lab.vpn("exclude", "enable", identifier)
    lab.vpn("exclude", "launch", identifier)
    name, _ = verify_direct(lab)
    lab.vpn("exclude", "remove", identifier)
    cleaned(name)
    assert before == lab.vpn("exclude", "list")["exclusions"]
    assert digest == lab.profile_digest()
    print("PASS add, launch, disable, enable and remove Chrome rule", flush=True)


if __name__ == "__main__":
    main()
