"""Locate and check Gum without starting a widget or running it as root."""

import os
import re
import shutil
import subprocess
from dataclasses import dataclass

from vpn_manager.errors import VpnError
from vpn_manager.linux.commands import SYSTEM_ENV, SYSTEM_PATH, run_terminal

PRIVATE_GUM = "/usr/local/lib/vpn-manager/gum"
RELEASES = "https://github.com/charmbracelet/gum/releases"
VERSION = re.compile(r"gum version v?(\d+)\.(\d+)\.(\d+)(?: \([^()\r\n]+\))?", re.ASCII)


@dataclass(frozen=True)
class GumCheck:
    status: str
    path: str | None = None
    version: str | None = None
    hint: str | None = None


def check_gum(path: str) -> GumCheck:
    """Check a specific executable with no terminal input and no raw output."""
    try:
        result = run_terminal(
            path, ["--version"], timeout_seconds=5, environment=SYSTEM_ENV, data="", quiet=True
        )
        match = VERSION.fullmatch(result.stdout.strip()) if result.returncode == 0 else None
        if match:
            parts = match.groups()
            version = ".".join(parts)
            if tuple(map(int, parts)) >= (0, 17, 0):
                return GumCheck("ready", path, version)
            return GumCheck(
                "outdated", version=version, hint=f"Update Gum to 0.17+ from {RELEASES}."
            )
    except (VpnError, subprocess.TimeoutExpired, ValueError):
        pass
    return GumCheck("failed", hint="Check that gum --version works, then retry vpn doctor.")


def find_gum(private_path: str = PRIVATE_GUM) -> GumCheck:
    if os.geteuid() == 0:
        return GumCheck("failed", hint="Run vpn doctor as the VPN Manager owner without sudo.")
    candidates = (
        shutil.which("gum"),
        shutil.which("gum", path=f"/usr/local/bin:{SYSTEM_PATH}"),
        private_path if os.path.lexists(private_path) else None,
    )
    first_issue = None
    for path in dict.fromkeys(candidates):
        if path is None:
            continue
        result = check_gum(path)
        if result.path:
            return result
        if first_issue is None:
            first_issue = result
    return first_issue or GumCheck("missing", hint=f"Install Gum 0.17+ from {RELEASES}.")
