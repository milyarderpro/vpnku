"""One transient application with a private resolver and an IPv4-only veth."""

import re
import uuid
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.linux import main_network, namespace, probes, systemd
from vpn_manager.linux.commands import run

LINK = "198.18.255.248/30"
GATEWAY = "198.18.255.249"
PEER = "198.18.255.250"
NAME = re.compile(r"vpd[0-9a-f]{12}")
FORWARDING = Path("/proc/sys/net/ipv4/ip_forward")
NSS = "/usr/local/lib/vpn-manager/nsswitch.conf"


def application(target: str) -> None:
    if target not in ("firefox", "firefox-esr", "thunderbird"):
        raise InputError("Cannot isolate this app. Use native Firefox, Firefox ESR or Thunderbird.")


def interface() -> str | None:
    marker = config.RUNTIME_DIR / "direct.json"
    if not marker.exists():
        return None
    data = config.read_json(marker)
    if not isinstance(data, dict) or not NAME.fullmatch(str(data.get("name"))):
        raise VpnError("Invalid Direct namespace state.")
    return data["name"]


def _unit(name: str) -> str:
    return f"vpn-manager-{name}.service"


def _resolver(uplinks: tuple[str, ...]) -> str:
    routes = main_network.rows(["ip", "-j", "-4", "route", "show", "table", "main"])
    try:
        conflict = not routes or any(
            IPv4Network(r["dst"]).overlaps(IPv4Network(LINK))
            for r in routes
            if r.get("dst") != "default"
        )
    except (KeyError, TypeError, ValueError):
        raise VpnError("Cannot verify Direct link routes.") from None
    if conflict:
        raise VpnError("Direct link conflicts with host routes.")
    devices = [r.get("dev") for r in routes if r.get("dst") == "default"]
    if len(devices) != 1 or devices[0] not in uplinks:
        raise VpnError("Direct needs a verified IPv4 uplink.")
    reply = run(["resolvectl", "dns", devices[0]])
    for word in reply.stdout.decode("ascii", "replace").partition(":")[2].split():
        try:
            address = IPv4Address(word)
        except ValueError:
            continue
        if not (
            address.is_loopback
            or address.is_multicast
            or address.is_unspecified
            or address.is_link_local
            or address in IPv4Network(LINK)
        ):
            return str(address)
    raise VpnError("No usable physical IPv4 DNS server.")


def prepare(target: str, uplinks: tuple[str, ...]) -> tuple[str, int, str]:
    application(target)
    uid = config.owner_uid()
    if FORWARDING.read_text().strip() != "1":
        raise VpnError("Direct requires existing IPv4 forwarding. Host settings unchanged.")
    display = Path(f"/run/user/{uid}/wayland-0")
    if not display.is_socket() or display.stat().st_uid != uid:
        raise VpnError("Direct requires the owner's Wayland session.")
    try:
        with Path("/usr/bin", target).open("rb") as binary:
            if binary.read(4) != b"\x7fELF":
                raise OSError
    except OSError:
        raise VpnError(
            "Direct requires a native binary. Snap and wrappers are unsupported."
        ) from None
    old = run(
        ["pgrep", "-u", str(uid), "-x", "firefox|firefox-bin|firefox-esr|thunderbird"], check=False
    )
    if old.returncode != 1:
        raise BusyError("Close existing browser or mail processes before starting Direct.")
    return "vpd" + uuid.uuid4().hex[:12], uid, _resolver(uplinks)


def create(name: str, dns: str, target: str) -> None:
    if namespace.resources_present(name) or interface():
        raise BusyError("Direct namespace already in use.")
    marker = config.RUNTIME_DIR / "direct.json"
    config.write_json(marker, {"name": name, "target": target})
    namespace.create_direct(name, GATEWAY, PEER, dns)


def launch(name: str, uid: int, target: str) -> None:
    application(target)
    if uid <= 0 or uid != config.owner_uid() or not namespace.namespace_exists(name):
        raise VpnError("Direct user or namespace could not be verified.")
    # A separate profile and no remote hand-off prevent reuse of a host process.
    # systemd applies the namespace, mounts and UID before exec.
    resolver = config.RUNTIME_DIR / (name + ".dns") / "resolv.conf"
    sandbox = [
        "systemd-run", "--collect", "--service-type=exec", f"--uid={uid}",
        "--property=NoNewPrivileges=yes", "--property=PrivateTmp=yes",
        "--property=RestrictNamespaces=~net", "--property=KillMode=control-group",
        f"--property=NetworkNamespacePath={namespace.NETNS_DIR / name}",
        f"--property=BindReadOnlyPaths={resolver}:/etc/resolv.conf {NSS}:/etc/nsswitch.conf",
        ("--property=InaccessiblePaths=-/run/dbus -/run/nscd "
         f"-/run/systemd/resolve/io.systemd.Resolve -/run/user/{uid}/bus"),
    ]
    probes.verify_direct([*sandbox, "--wait", "--pipe", "--quiet", "--"])
    run(
        [
            *sandbox,
            "--unit=" + _unit(name),
            "--property=StandardOutput=null",
            "--property=StandardError=null",
            f"--property=RuntimeDirectory={name}",
            "--property=RuntimeDirectoryMode=0700",
            f"--setenv=XDG_RUNTIME_DIR=/run/user/{uid}",
            "--setenv=WAYLAND_DISPLAY=wayland-0",
            "--setenv=MOZ_ENABLE_WAYLAND=1",
            "--setenv=DBUS_SESSION_BUS_ADDRESS=disabled:",
            "--",
            f"/usr/bin/{target}",
            "--no-remote",
            "--profile",
            f"/run/{name}",
        ]
    )
    if systemd.service_state(_unit(name)) != "active":
        raise VpnError("Direct application did not start.")


def stop(name: str) -> None:
    if interface() != name:
        raise VpnError("Direct namespace ownership changed.")
    if running(name):
        systemd.change_services("stop", _unit(name))
    namespace.remove_namespace(name)
    (config.RUNTIME_DIR / "direct.json").unlink(missing_ok=True)


def running(name: str) -> bool:
    return systemd.service_state(_unit(name)) not in {"inactive", "failed"}


def matches(target: str) -> bool:
    return config.read_json(config.RUNTIME_DIR / "direct.json")["target"] == target
