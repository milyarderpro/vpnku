"""Exercise installed Google Chrome in the disposable VM's owner XRDP session."""

import hashlib
import json
import os
import pwd
import shlex
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from vpn_manager import config
from vpn_manager.linux import desktop_apps, direct, namespace
from vpn_manager.services import automatic

FORWARD_JOURNAL = config.STATE_DIR / "direct-forward.json"
LOCK_BUSY = {
    "schema_version": 1,
    "message": "Ada pemeriksaan atau perubahan VPN yang berjalan. Coba lagi.",
}
ADMIN_READY = Path("/run/vpn-lab-chrome-ready")
ADMIN_CHECKED = Path("/run/vpn-lab-chrome-checked")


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
            "runuser",
            "-u",
            owner.pw_name,
            "--",
            "env",
            f"DISPLAY={display}",
            f"XAUTHORITY={authority}",
            "XDG_SESSION_TYPE=x11",
        ]
        self.profile = self.home / ".config/google-chrome"

    def command(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(
            [*self.owner, *args],
            check=check,
            text=True,
            capture_output=True,
            timeout=35,
        )

    def vpn(self, *args: str, refusal: str | None = None) -> dict:
        # Only the initial lock refusal for these commands is safe to repeat.
        deadline = time.monotonic() + 10
        while True:
            result = self.command("vpn", *args, "--json", check=False)
            if (
                args[0] not in {"exclude", "run"}
                or result.returncode != 4
                or json.loads(result.stdout) != LOCK_BUSY
                or time.monotonic() >= deadline
            ):
                break
            print("Waiting for the guest change lock before", args[0], args[1], flush=True)
            time.sleep(0.4)
        if refusal is None:
            assert result.returncode == 0, (args, result.stdout, result.stderr)
        else:
            assert result.returncode != 0 and refusal in (result.stdout + result.stderr), (
                args,
                result.stdout,
                result.stderr,
            )
        return json.loads(result.stdout)

    def trust_lab_ca(self) -> None:
        for path in (self.home / ".pki/nssdb", self.home / ".local/share/pki/nssdb"):
            self.command("mkdir", "-p", str(path))
            database = f"sql:{path}"
            self.command("certutil", "-N", "--empty-password", "-d", database)
            self.command(
                "certutil",
                "-A",
                "-d",
                database,
                "-n",
                "VPN lab",
                "-t",
                "C,,",
                "-i",
                "/usr/local/share/ca-certificates/lab.crt",
            )

    def window(self, pid: int) -> str:
        return wait_for(
            lambda: next(
                iter(
                    self.command(
                        "xdotool",
                        "search",
                        "--onlyvisible",
                        "--pid",
                        str(pid),
                        check=False,
                    ).stdout.splitlines()
                ),
                None,
            ),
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
        with subprocess.Popen(
            [
                *self.owner,
                "google-chrome-stable",
                "--no-first-run",
                "--no-default-browser-check",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
        ) as chrome:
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
                if (
                    process.stat().st_uid == self.uid
                    and (process / "ns/net").stat().st_ino == Path("/proc/1/ns/net").stat().st_ino
                    and b"--type=" not in (process / "cmdline").read_bytes()
                ):
                    return int(pid)
            except FileNotFoundError:
                continue
        return None

    def verify_proxies(self) -> None:
        for port, address in ((1080, "8.8.8.8"), (1081, "1.1.1.1")):
            response = self.command(
                "curl",
                "-fsS",
                "--max-time",
                "4",
                "--socks5-hostname",
                f"127.0.0.1:{port}",
                "https://api.ipify.org/",
            )
            assert response.stdout.strip() == address
        print("PASS both SOCKS5 egress IPs with Chrome Direct active", flush=True)

    def profile_digest(self) -> bytes:
        return hashlib.sha256((self.profile / "Default/Preferences").read_bytes()).digest()


def forwarding_rules() -> list[str]:
    return subprocess.check_output(
        ["iptables", "-w", "3", "-S", "FORWARD"],
        text=True,
        timeout=5,
    ).splitlines()


def cleaned(name: str) -> None:
    start = time.monotonic()
    wait_for(
        lambda: (
            not direct.interface()
            and not namespace.resources_present(name)
            and not Path("/run", name).exists()
            and not FORWARD_JOURNAL.exists()
            and all(name not in rule for rule in forwarding_rules())
        ),
        "Direct namespace, temporary profile or forwarding rules remain",
        seconds=45,
    )
    print(f"PASS Direct cleanup after {time.monotonic() - start:.1f}s", flush=True)


def session() -> tuple[str, int, Path]:
    name = direct.interface()
    assert name and direct.running(name)
    unit = f"vpn-manager-{name}.service"
    properties = subprocess.check_output(
        ["systemctl", "show", "-p", "MainPID", "-p", "ControlGroup", unit],
        text=True,
        timeout=5,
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
            fields = dict(
                line.split(":", 1) for line in (process / "status").read_text().splitlines()
            )
            if (
                fields["Seccomp"].strip() == "2"
                and fields["NoNewPrivs"].strip() == "1"
                and len(fields["NSpid"].split()) > 1
                and (process / "ns/net").stat().st_ino
                != (Path("/proc") / str(browser) / "ns/net").stat().st_ino
            ):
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
    assert f"--user-data-dir=/run/{name}".encode() in (process / "cmdline").read_bytes().split(
        b"\0"
    )
    uplink = subprocess.check_output(
        ["ip", "-j", "-4", "route", "show", "table", "main", "default"],
        text=True,
        timeout=5,
    )
    (route,) = json.loads(uplink)
    device = route["dev"]
    tag = ["-m", "comment", "--comment", f"vpn-manager-direct-{name}", "-j", "ACCEPT"]
    subprocess.run(
        [
            "iptables",
            "-C",
            "FORWARD",
            "-i",
            name,
            "-o",
            device,
            "-s",
            "198.18.255.250/32",
            "-m",
            "conntrack",
            "--ctstate",
            "NEW,ESTABLISHED,RELATED",
            *tag,
        ],
        check=True,
        timeout=5,
    )
    subprocess.run(
        [
            "iptables",
            "-C",
            "FORWARD",
            "-i",
            device,
            "-o",
            name,
            "-d",
            "198.18.255.250/32",
            "-m",
            "conntrack",
            "--ctstate",
            "ESTABLISHED,RELATED",
            "--ctdir",
            "REPLY",
            *tag,
        ],
        check=True,
        timeout=5,
    )
    assert len([line for line in forwarding_rules() if "vpn-manager-direct-" in line]) == 2
    assert config.read_json(FORWARD_JOURNAL) == {"name": name, "uplink": device}
    window = lab.window(pid)
    lab.visit(window, "direct", "VPN lab host 9.9.9.9")
    wait_for(lambda: sandboxed(pid, processes), "Chrome renderer sandbox not verified")
    print("PASS Direct Chrome UID, network, resolver and renderer sandbox", flush=True)
    return name, window


def managed_session(target: str) -> tuple[str, int]:
    def available():
        for name, value in direct.installed_apps().items():
            if target == value and direct.running(name):
                pid = subprocess.check_output(
                    [
                        "systemctl",
                        "show",
                        "-p",
                        "MainPID",
                        "--value",
                        f"vpn-manager-{name}.service",
                    ],
                    text=True,
                    timeout=5,
                ).strip()
                if pid.isdecimal() and int(pid) > 0:
                    return name, int(pid)
        return None

    return wait_for(available, f"Missing installed app session: {target}")


def verify_installed_apps(lab: ChromeLab) -> None:
    toy = "vpn-lab-viewer.desktop"
    desktop = Path("/usr/local/share/applications") / toy
    desktop.parent.mkdir(parents=True, exist_ok=True)
    desktop.write_text(
        "[Desktop Entry]\nType=Application\nName=Lab Viewer\n"
        "Exec=/usr/bin/xmessage -name vpn-lab-viewer VPN lab\n",
    )
    chrome = "google-chrome.desktop"
    # The legacy probe initialized the disposable profile with --no-first-run.
    # Mark that fixture initialized so the unmodified desktop launcher opens a tab.
    lab.command("touch", str(lab.profile / "First Run"))
    shortcut = lab.home / "Desktop/google-chrome.desktop"
    lab.command("mkdir", "-p", str(shortcut.parent))
    lab.command("cp", "/usr/share/applications/google-chrome.desktop", str(shortcut))
    lab.command("chmod", "+x", str(shortcut))
    panel = lab.home / ".config/xfce4/panel/launcher-1/123.desktop"
    original = shortcut.read_bytes()
    panel_original = panel.read_bytes()
    late = shortcut.with_name("New shortcut.desktop")
    route = "menu"
    ids = {}
    try:
        for app in (toy, chrome):
            rules = lab.vpn("exclude", "add", "app", app)["exclusions"]
            ids[app] = str(rules[-1]["id"])
            lab.command("gtk-launch", app.removesuffix(".desktop"))
            managed_session(app)
            wait_for(
                lambda: (
                    lab.command("vpn", "exclude", "list", "--json", check=False).returncode == 0
                ),
                "Installed-app launch transaction did not finish",
            )
        viewer, viewer_pid = managed_session(toy)
        browser, browser_pid = managed_session(chrome)
        assert viewer != browser
        for name, pid in ((viewer, viewer_pid), (browser, browser_pid)):
            process = Path("/proc") / str(pid)
            assert process.stat().st_uid == lab.uid
            assert (process / "ns/net").stat().st_ino == Path("/run/netns", name).stat().st_ino
            assert "nameserver 10.0.2.2" in (process / "root/etc/resolv.conf").read_text()

        def browser_window():
            matching = lab.command(
                "xdotool",
                "search",
                "--all",
                "--onlyvisible",
                "--pid",
                str(browser_pid),
                "--class",
                "google-chrome",
                check=False,
            ).stdout.splitlines()
            for candidate in matching:
                title = lab.command("xdotool", "getwindowname", candidate, check=False).stdout
                if "Google Chrome" in title or title.startswith("New Tab"):
                    return candidate
            return None

        try:
            window = wait_for(browser_window, "No Chrome browser window from the XFCE launcher", 30)
            lab.visit(window, "direct", "VPN lab host 9.9.9.9")
        except (AssertionError, subprocess.CalledProcessError):
            for candidate in lab.command(
                "xdotool",
                "search",
                "--onlyvisible",
                "--pid",
                str(browser_pid),
                check=False,
            ).stdout.splitlines()[:5]:
                props = lab.command("xprop", "-id", candidate, "WM_CLASS", "WM_NAME", check=False)
                print(props.stdout.strip(), flush=True)
            probe = subprocess.run(
                [
                    "nsenter",
                    "-t",
                    str(browser_pid),
                    "-m",
                    "-n",
                    "--",
                    "curl",
                    "-qfsS",
                    "--max-time",
                    "4",
                    "https://direct.ipify.org/",
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=6,
            )
            print(f"Browser namespace HTTPS probe exit: {probe.returncode}", flush=True)
            raise
        lab.verify_proxies()
        lab.vpn("exclude", "disable", ids[toy])
        assert (
            not namespace.resources_present(viewer) and not Path("/proc", str(viewer_pid)).exists()
        )
        assert direct.running(browser)
        assert lab.command("xdotool", "getwindowname", window).stdout.startswith("VPN lab host")
        lab.close(window)
        wait_for(lambda: not direct.installed_apps(), "Installed-app cleanup did not finish", 45)
        assert not namespace.resources_present(browser)
        assert not (config.RUNTIME_DIR / (browser + ".launch")).exists()
        route = "monitor"
        lab.command("cp", "/usr/share/applications/google-chrome.desktop", str(late))
        wait_for(lambda: b"exclude open" in late.read_bytes(), "New desktop shortcut not managed")
        assert b"exclude open" in panel.read_bytes()
        for route in ("desktop", "panel", "new"):
            if route == "panel":
                lab.command("xdotool", "mousemove", "18", "18", "click", "1")
            else:
                lab.command("gio", "launch", str(shortcut if route == "desktop" else late))
            browser, browser_pid = managed_session(chrome)
            window = wait_for(browser_window, f"No Chrome window via {route}", 30)
            lab.visit(window, "direct", "VPN lab host 9.9.9.9")
            process = Path("/proc") / str(browser_pid)
            assert (process / "ns/net").stat().st_ino == Path("/run/netns", browser).stat().st_ino
            assert "nameserver 10.0.2.2" in (process / "root/etc/resolv.conf").read_text()
            group = (process / "cgroup").read_text().strip().split("::")[-1]
            tasks = Path("/sys/fs/cgroup") / group.lstrip("/") / "cgroup.procs"
            wait_for(partial(sandboxed, browser_pid, tasks), f"Missing sandbox via {route}")
            lab.verify_proxies()
            assert lab.command("curl", "-fsS", "https://api.ipify.org/").stdout.strip() == "8.8.4.4"
            lab.close(window)
            wait_for(lambda: not direct.installed_apps(), "Shortcut cleanup failed", 45)
            print(f"PASS Chrome {route} Direct, DNS, sandbox and primary isolation", flush=True)
        route = "restore"
        lab.vpn("exclude", "disable", ids[chrome])
        assert shortcut.read_bytes() == late.read_bytes() == original
        assert panel.read_bytes() == panel_original
        subprocess.run(
            [*lab.owner, "gio", "launch", str(shortcut)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
        pid = wait_for(lab.ordinary_pid, "Restored shortcut did not launch")
        ordinary = lab.window(pid)
        lab.visit(ordinary, "normal", "VPN lab primary 8.8.4.4")
        lab.vpn("exclude", "enable", ids[chrome])
        template = shlex.split(desktop_apps.system_entry(chrome).fields["Exec"])
        refused = lab.command(
            "vpn",
            "exclude",
            "open",
            chrome,
            "--json",
            "--",
            *(arg for arg in template if arg != "%U"),
            check=False,
        )
        assert refused.returncode == 4 and "Close the running application" in refused.stdout
        lab.close(ordinary)
        wait_for(lambda: not lab.ordinary_pid(), "Old Chrome process remains")
        lab.vpn("exclude", "remove", ids.pop(chrome))
        assert shortcut.read_bytes() == late.read_bytes() == original
        assert panel.read_bytes() == panel_original
        print(
            "PASS XFCE desktop entries, Chrome public IP, selective revocation and cleanup",
            flush=True,
        )
    except Exception as exc:
        print(
            f"::error file=tests/vm/chrome_probe.py,line={exc.__traceback__.tb_lineno}::"
            f"XFCE {route} failed ({type(exc).__name__})",
            file=sys.stderr,
        )
        raise
    finally:
        for identifier in ids.values():
            lab.vpn("exclude", "remove", identifier)
        desktop.unlink()


def verify_reconnect(
    lab: ChromeLab, window: str, original: tuple[str, int, Path], stage: str
) -> None:
    lab.command("vpn", "ready", "primary")
    assert lab.vpn("public-access", "show")["public_access"] == "automatic"
    assert session() == original
    assert (
        lab.command("curl", "-4fsS", "--max-time", "6", "https://api.ipify.org/").stdout.strip()
        == "8.8.4.4"
    )
    # Start with a blank tab so the old page title cannot satisfy this probe.
    lab.command("xdotool", "windowactivate", "--sync", window)
    lab.command("xdotool", "key", "--clearmodifiers", "ctrl+t")
    wait_for(
        lambda: "VPN lab" not in lab.command("xdotool", "getwindowname", window).stdout,
        "New tab did not open",
    )
    lab.visit(window, "direct-" + stage, "VPN lab host 9.9.9.9")
    lab.verify_proxies()
    print(
        f"PASS Automatic {stage} with original Chrome Direct process and main VPN ready", flush=True
    )


def scheduled_restart(lab: ChromeLab) -> None:
    index = Path("/sys/class/net/vpmmain0/ifindex")
    previous = index.read_text()
    setting = lab.vpn("schedule", "primary", "1m")["scheduled_reconnect"]
    assert setting["status"] == "scheduled" and setting["after_ip"] is None, setting

    def complete() -> bool:
        state = automatic._state("primary")
        return state is not None and state.after_ip is not None

    wait_for(complete, "Scheduled restart did not verify the new IP", seconds=120)
    report = lab.vpn("schedule", "primary", "status")["scheduled_reconnect"]
    assert report["status"] == "scheduled" and index.read_text() != previous, report
    assert report["before_ip"] == report["after_ip"] == "8.8.4.4", report
    lab.vpn("schedule", "primary", "off")


def main() -> None:
    assert Path("/var/lib/cloud/data/instance-id").read_text().strip() == "vpn-lab"
    lab = ChromeLab()
    if sys.argv[1] == "installed":
        verify_installed_apps(lab)
        return
    if sys.argv[1] == "blocked":
        lab.vpn("run", "direct", "chrome", refusal="Direct DNS unavailable")
        assert not direct.interface() and not lab.ordinary_pid()
        assert not list(namespace.NETNS_DIR.glob("vpd*"))
        assert not list(Path("/run").glob("vpd*"))
        assert not FORWARD_JOURNAL.exists()
        assert all("vpn-manager-direct-" not in rule for rule in forwarding_rules())
        print(
            "PASS external nft drop blocks Direct and failed launch removes both allow rules",
            flush=True,
        )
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

    with config.change_lock(wait_seconds=10):
        refused = lab.command("vpn", "exclude", "add", "app", "chrome", "--json", check=False)
        assert refused.returncode == 4 and json.loads(refused.stdout) == LOCK_BUSY
    assert lab.vpn("exclude", "list")["exclusions"] == before
    rules = lab.vpn("exclude", "add", "app", "chrome")["exclusions"]
    assert rules[:-1] == before and rules[-1]["target"] == "chrome"
    print("PASS Busy before mutation left rules unchanged, then added Chrome once", flush=True)
    rule = rules[-1]
    identifier = str(rule["id"])
    lab.vpn("exclude", "launch", identifier)
    name, direct_window = verify_direct(lab)
    original = session()
    assert lab.vpn("public-access", "show")["public_access"] == "automatic"
    with lab.ordinary() as ordinary:
        lab.visit(ordinary, "parallel", "VPN lab primary 8.8.4.4")
        lab.verify_proxies()
        # F12: freeze automatic repair to observe a real outage, not a manual Disconnect.
        subprocess.run(
            ["systemctl", "stop", "vpn-manager-auto@primary.timer"], check=True, timeout=15
        )
        subprocess.run(["ip", "link", "delete", "vpmmain0"], check=True, timeout=5)
        result = lab.command(
            "curl",
            "-fsS",
            "--max-time",
            "3",
            "--noproxy",
            "*",
            "--resolve",
            "api.ipify.org:443:93.184.215.14",
            "https://api.ipify.org/",
            check=False,
        )
        assert result.returncode in (7, 28), result.stdout
        lab.visit(direct_window, "direct-down", "VPN lab host 9.9.9.9")
        lab.verify_proxies()
        print("PASS main kill switch blocks host with Direct and SOCKS5 still online", flush=True)
        lab.vpn("up", "primary")
        verify_reconnect(lab, direct_window, original, "reconnect")
        scheduled_restart(lab)
        verify_reconnect(lab, direct_window, original, "scheduled")
        lab.close(ordinary)
    wait_for(lambda: not lab.ordinary_pid(), "Ordinary Chrome did not close")
    digest = lab.profile_digest()
    ADMIN_READY.touch()
    wait_for(ADMIN_CHECKED.exists, "Mesh admin check did not finish during Chrome Direct", 45)
    assert session() == original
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

    lab.vpn("run", "direct", "chrome")
    name, pid, _ = session()
    os.kill(pid, signal.SIGKILL)
    cleaned(name)
    print("PASS forwarding and namespace cleanup after Chrome crash", flush=True)

    lab.vpn("run", "direct", "chrome")
    orphan, pid, _ = session()
    cleanup_unit = f"vpn-manager-direct-cleanup@{orphan}.service"
    subprocess.run(["systemctl", "mask", "--runtime", cleanup_unit], check=True, timeout=8)
    try:
        os.kill(pid, signal.SIGKILL)
        wait_for(lambda: not direct.running(orphan), "Simulated stale session is still running")
        assert FORWARD_JOURNAL.exists()
        assert sum(orphan in rule for rule in forwarding_rules()) == 2
        lab.vpn("run", "direct", "chrome")
        assert all(orphan not in rule for rule in forwarding_rules())
        assert not namespace.resources_present(orphan)
    finally:
        subprocess.run(["systemctl", "unmask", "--runtime", cleanup_unit], check=True, timeout=8)
    name, window = verify_direct(lab)
    lab.close(window)
    cleaned(name)
    print(
        "PASS next Direct launch recovered stale forwarding after interrupted cleanup", flush=True
    )


if __name__ == "__main__":
    main()
