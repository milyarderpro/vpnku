"""Bootstrap an application after systemd has applied the user and namespace."""

import json
import os
import sys
from pathlib import Path


def existing_process(executable: str) -> bool:
    binary = Path(executable).resolve()
    parent = binary.parent
    # Native wrappers may exec a sibling binary in an app installation directory.
    private_directory = any(
        parent.is_relative_to(root) and parent != root
        for root in (
            Path("/opt"),
            Path("/usr/lib"),
            Path("/usr/local/lib"),
        )
    )
    for pid in Path("/proc").iterdir():
        if not pid.name.isdigit():
            continue
        try:
            if pid.stat().st_uid != os.getuid():
                continue
            process = (pid / "exe").readlink()
            if process == binary or (private_directory and process.parent == parent):
                return True
            if executable.encode() in (pid / "cmdline").read_bytes().split(b"\0")[:2]:
                return True
        except OSError:
            continue
    return False


def main() -> int:
    if os.getuid() == 0:
        return 1
    try:
        command, environment = json.load(sys.stdin)
        if existing_process(command[0]):
            return 4
        with open(os.devnull, "rb") as empty:
            os.dup2(empty.fileno(), 0)
        os.execve(command[0], command, {**os.environ, **environment})
    except (OSError, ValueError):
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
