"""Run inside the disposable guest. Substitute only the desktop prerequisites and binary."""

import sys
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
    store = ProfileStore()
    name = "vpd0123456789ab"
    prepared = name, config.owner_uid(), "192.0.2.53", direct.Desktop(())
    run = direct.run

    def desktop(args):
        assert args[0] == "systemd-run" and args[-4] == "/usr/bin/firefox"
        return run([*args[:-4], "/usr/bin/sleep", "60"])

    rules = exclusions.execute(parse_arguments(["exclude", "add", "app", "firefox"]), store)
    identifier = str(rules["exclusions"][-1]["id"])
    with (patch.object(direct, "prepare", return_value=prepared),
          patch.object(direct, "run", side_effect=desktop) as start):
        try:
            exclusions.execute(parse_arguments(["exclude", "launch", identifier]), store)
        except VpnError as error:
            if sys.argv[1] != "blocked" or "Direct DNS unavailable" not in str(error):
                raise
            start.assert_not_called()
        else:
            assert sys.argv[1] == "allowed" and direct.running(name)
            start.assert_called_once()
    exclusions.execute(parse_arguments(["exclude", "remove", identifier]), store)
    assert direct.interface() is None and not namespace.resources_present(name)


if __name__ == "__main__":
    main()
