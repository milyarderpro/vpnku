"""Launch a native X11 client in the real XRDP XFCE session of the lab owner."""

import os
import pwd
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

from vpn_manager import config
from vpn_manager.arguments import parse_arguments
from vpn_manager.errors import VpnError
from vpn_manager.linux import direct, namespace
from vpn_manager.services import exclusions
from vpn_manager.services.profiles import ProfileStore


def main() -> None:
    if Path("/var/lib/cloud/data/instance-id").read_text().strip() != "vpn-lab":
        raise RuntimeError("Disposable VM required")
    uid = config.owner_uid()
    owner = pwd.getpwuid(uid)
    display, authority = (Path(owner.pw_dir) / "lab-desktop").read_text().splitlines()
    environment = {"DISPLAY": display, "XAUTHORITY": authority, "XDG_SESSION_TYPE": "x11"}
    assert int(display.removeprefix(":").split(".", 1)[0]) >= 10
    store = ProfileStore()
    rules = exclusions.execute(parse_arguments(["exclude", "add", "app", "firefox"]), store)
    identifier = str(rules["exclusions"][-1]["id"])
    with (
        patch.object(direct, "_binary", return_value=Path("/usr/bin/xmessage")),
        patch.object(
            direct,
            "_app_command",
            return_value=[
                "/usr/bin/xmessage",
                "-name",
                "vpn-lab-direct",
                "-timeout",
                "15",
                "VPN lab",
            ],
        ) as application,
    ):
        try:
            exclusions.execute(
                parse_arguments(["exclude", "launch", identifier]), store, environment
            )
        except VpnError as error:
            if sys.argv[1] != "blocked" or "Direct DNS unavailable" not in str(error):
                raise
            application.assert_not_called()
        else:
            assert sys.argv[1] == "allowed"
            application.assert_called_once()
            verify_window(uid, owner.pw_name, environment)
    exclusions.execute(parse_arguments(["exclude", "remove", identifier]), store)
    assert direct.interface() is None


def verify_window(uid: int, owner: str, environment: dict[str, str]) -> None:
    name = direct.interface()
    assert name and direct.running(name)
    unit = f"vpn-manager-{name}.service"
    pid = subprocess.check_output(
        ["systemctl", "show", "--property=MainPID", "--value", unit],
        text=True,
    ).strip()
    assert pid.isdigit() and int(pid) > 0
    process = Path("/proc") / pid
    assert process.stat().st_uid == uid
    assert (process / "ns/net").stat().st_ino == Path("/run/netns", name).stat().st_ino
    assert "nameserver 10.0.2.2" in (process / "root/etc/resolv.conf").read_text()
    assert (process / "root/run" / name).stat().st_uid == uid

    command = [
        "runuser",
        "-u",
        owner,
        "--",
        "env",
        *(f"{k}={v}" for k, v in environment.items()),
        "xwininfo",
        "-root",
        "-tree",
    ]
    for _ in range(15):
        windows = subprocess.check_output(command, env=os.environ, timeout=1)
        if b"vpn-lab-direct" in windows:
            break
        time.sleep(0.3)
    else:
        raise AssertionError("Direct window was not displayed in the XRDP desktop")
    exit_seen = None
    for _ in range(50):
        if direct.interface() is None:
            assert not namespace.resources_present(name)
            seconds = 0 if exit_seen is None else time.monotonic() - exit_seen
            print(f"PASS X11 Direct cleanup after {seconds:.1f}s", flush=True)
            return
        if exit_seen is None and not direct.running(name):
            exit_seen = time.monotonic()
        time.sleep(1)
    raise AssertionError("Direct namespace was not cleaned up after normal exit")


if __name__ == "__main__":
    main()
