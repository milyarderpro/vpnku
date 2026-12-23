"""One transient application with a private resolver and an IPv4-only veth."""

import pwd
import re
import shlex
import stat
import uuid
from dataclasses import dataclass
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
UPLINK = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}")
FORWARDING = Path("/proc/sys/net/ipv4/ip_forward")
NSS = "/usr/local/lib/vpn-manager/nsswitch.conf"
X11_DIR = Path("/tmp/.X11-unix")
USER_RUNTIME = Path("/run/user")
X11_DISPLAY = re.compile(r"(?:unix)?:(?P<number>[0-9]{1,5})(?:\.[0-9]{1,3})?")
WAYLAND_DISPLAY = re.compile(r"wayland-[0-9]{1,5}")


@dataclass(frozen=True)
class Desktop:
    environment: tuple[str, ...]
    x11_socket: Path | None = None


def desktop(uid: int, environment: dict[str, str]) -> Desktop:
    runtime = USER_RUNTIME / str(uid)
    wayland = environment.get("WAYLAND_DISPLAY")
    display = environment.get("DISPLAY")
    try:
        if (wayland and environment.get("XDG_SESSION_TYPE") != "x11") or not display:
            wayland = wayland or "wayland-0"
            if not WAYLAND_DISPLAY.fullmatch(wayland):
                raise ValueError
            directory = runtime.lstat()
            socket = (runtime / wayland).lstat()
            if (
                directory.st_uid != uid or not stat.S_ISDIR(directory.st_mode)
                or directory.st_mode & 0o077
                or socket.st_uid != uid or not stat.S_ISSOCK(socket.st_mode)
            ):
                raise ValueError
            return Desktop((f"XDG_RUNTIME_DIR={runtime}", f"WAYLAND_DISPLAY={wayland}",
                            "MOZ_ENABLE_WAYLAND=1"))
        match = X11_DISPLAY.fullmatch(display)
        if match is None:
            raise ValueError
        socket_path = X11_DIR / ("X" + match["number"])
        directory = X11_DIR.lstat()
        socket = socket_path.lstat()
        authority = Path(environment.get("XAUTHORITY") or
                         (Path(pwd.getpwuid(uid).pw_dir) / ".Xauthority"))
        if not authority.is_absolute() or not str(authority).isprintable():
            raise ValueError
        cookie = authority.stat()
        if (
            directory.st_uid != 0 or not stat.S_ISDIR(directory.st_mode)
            or not directory.st_mode & stat.S_ISVTX
            or socket.st_uid not in (0, uid) or not stat.S_ISSOCK(socket.st_mode)
            or cookie.st_uid != uid or not stat.S_ISREG(cookie.st_mode)
            or cookie.st_mode & 0o077 or not cookie.st_mode & stat.S_IRUSR
        ):
            raise ValueError
        return Desktop((f"DISPLAY={display.removeprefix('unix')}", f"XAUTHORITY={authority}",
                        "MOZ_ENABLE_WAYLAND=0", "GDK_BACKEND=x11"), socket_path)
    except (KeyError, OSError, ValueError):
        raise VpnError("Start Direct from the owner's local XFCE or Wayland session.") from None


def application(target: str) -> None:
    if target not in ("firefox", "firefox-esr", "thunderbird", "chrome"):
        raise InputError("Use native Chrome, Firefox, Firefox ESR or Thunderbird for Direct.")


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


def _resolver(uplinks: tuple[str, ...]) -> tuple[str, str]:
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
            return devices[0], str(address)
    raise VpnError("No usable physical IPv4 DNS server.")


def _binary(target: str) -> Path:
    if target == "chrome":
        return Path("/opt/google/chrome/chrome")
    return Path("/usr/bin", target)


def _app_command(target: str, name: str) -> list[str]:
    if target == "chrome":
        return [
            str(_binary(target)), f"--user-data-dir=/run/{name}",
            "--no-first-run", "--no-default-browser-check",
        ]
    return [str(_binary(target)), "--no-remote", "--profile", f"/run/{name}"]


def prepare(
    target: str, uplinks: tuple[str, ...], environment: dict[str, str],
) -> tuple[str, int, str, str, Desktop]:
    application(target)
    uid = config.owner_uid()
    if FORWARDING.read_text().strip() != "1":
        raise VpnError("Direct requires existing IPv4 forwarding. Host settings unchanged.")
    session = desktop(uid, environment)
    try:
        with _binary(target).open("rb") as binary:
            if binary.read(4) != b"\x7fELF":
                raise OSError
    except OSError:
        raise VpnError(
            "Direct requires a native binary. Snap and wrappers are unsupported."
        ) from None
    processes = "chrome" if target == "chrome" else "firefox|firefox-bin|firefox-esr|thunderbird"
    old = run(["pgrep", "-u", str(uid), "-x", processes], check=False)
    if old.returncode != 1:
        raise BusyError("Close existing browser or mail processes before starting Direct.")
    uplink, dns = _resolver(uplinks)
    return "vpd" + uuid.uuid4().hex[:12], uid, dns, uplink, session


def create(name: str, dns: str, target: str) -> None:
    if namespace.resources_present(name) or interface():
        raise BusyError("Direct namespace already in use.")
    marker = config.RUNTIME_DIR / "direct.json"
    config.write_json(marker, {"name": name, "target": target})
    namespace.create_direct(name, GATEWAY, PEER, dns)


def _forwarding_journal() -> Path:
    return config.STATE_DIR / "direct-forward.json"


def _forward_chain() -> list[str]:
    entries = main_network.nft_objects(["list", "chains"])
    if entries is None:
        raise VpnError("Cannot inspect the Direct forwarding firewall.")
    if not any(
        chain.get("family") == "ip" and chain.get("table") == "filter"
        and chain.get("name") == "FORWARD"
        for entry in entries if (chain := entry.get("chain"))
    ):
        return []
    return _iptables("-S", "FORWARD").stdout.decode("ascii", "replace").splitlines()


def _iptables(*args: str, check: bool = True):
    return run(["iptables-nft", "-w", "3", *args], check=check)


def _forward_rules(name: str, uplink: str) -> tuple[list[str], list[str]]:
    if not NAME.fullmatch(name) or not UPLINK.fullmatch(uplink) or uplink == name:
        raise VpnError("Invalid Direct forwarding ownership.")
    tag = ["-m", "comment", "--comment", f"vpn-manager-direct-{name}", "-j", "ACCEPT"]
    return (
        ["-i", name, "-o", uplink, "-s", PEER + "/32",
         "-m", "conntrack", "--ctstate", "NEW,ESTABLISHED,RELATED", *tag],
        ["-i", uplink, "-o", name, "-d", PEER + "/32",
         "-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "--ctdir", "REPLY", *tag],
    )


def _change_forward_rules(action: str, rules: list[list[str]]) -> None:
    if rules:
        lines = ["*filter", *(shlex.join([action, "FORWARD", *rule]) for rule in rules), "COMMIT"]
        run(["iptables-nft-restore", "--wait", "3", "--noflush"],
            data=("\n".join(lines) + "\n").encode("ascii"))


def allow_forwarding(name: str, uplink: str) -> None:
    """Add an exception to the known Docker default drop, after all its jumps."""
    rules = _forward_rules(name, uplink)
    if not namespace.namespace_exists(name) or interface() != name or _forwarding_journal().exists():
        raise VpnError("Cannot verify ownership of Direct forwarding.")
    before = _forward_chain()
    docker = ["-P FORWARD DROP", "-A FORWARD -j DOCKER-USER", "-A FORWARD -j DOCKER-FORWARD"]
    if before not in (docker, [*docker, "-A FORWARD -j ts-forward"]):
        return
    user = _iptables("-S", "DOCKER-USER").stdout.decode("ascii", "replace").splitlines()
    if user not in (["-N DOCKER-USER"], ["-N DOCKER-USER", "-A DOCKER-USER -j RETURN"]):
        return
    config.write_json(_forwarding_journal(), {"name": name, "uplink": uplink})
    _change_forward_rules("-A", list(rules))
    after = _forward_chain()
    if after[:-2] != before or any(
        _iptables("-C", "FORWARD", *rule, check=False).returncode for rule in rules
    ):
        raise VpnError("Direct forwarding changed during launch.")


def remove_forwarding(name: str | None = None) -> None:
    """Recover the exact rules recorded before mutation, even without /run."""
    journal = _forwarding_journal()
    if not journal.exists():
        return
    record = config.read_json(journal)
    if (not isinstance(record, dict) or set(record) != {"name", "uplink"}
            or not all(isinstance(value, str) for value in record.values())
            or (name is not None and name != record["name"])):
        raise VpnError("Invalid Direct forwarding journal.")
    rules = _forward_rules(record["name"], record["uplink"])
    if _forward_chain():
        installed = []
        for rule in rules:
            result = _iptables("-C", "FORWARD", *rule, check=False)
            if result.returncode == 0:
                installed.append(rule)
            elif result.returncode != 1:
                raise VpnError("Cannot verify Direct forwarding cleanup.")
        _change_forward_rules("-D", installed)
        if any(f"vpn-manager-direct-{record['name']}" in line for line in _forward_chain()):
            raise VpnError("Direct forwarding rules are still present.")
    journal.unlink()
    config.sync_directory(journal.parent)


def launch(name: str, uid: int, target: str, session: Desktop) -> None:
    application(target)
    if not NAME.fullmatch(name) or uid <= 0 or uid != config.owner_uid() or not namespace.namespace_exists(name):
        raise VpnError("Direct user or namespace could not be verified.")
    # A separate profile and no remote hand-off prevent reuse of a host process.
    # systemd applies the namespace, mounts and UID before exec.
    resolver = config.RUNTIME_DIR / (name + ".dns") / "resolv.conf"
    binds = f"{resolver}:/etc/resolv.conf {NSS}:/etc/nsswitch.conf"
    service = [
        "systemd-run", "--collect", "--service-type=exec", f"--uid={uid}",
        "--property=NoNewPrivileges=yes", "--property=PrivateTmp=yes",
        "--property=KillMode=control-group",
        f"--property=NetworkNamespacePath={namespace.NETNS_DIR / name}",
        ("--property=InaccessiblePaths=-/run/dbus -/run/nscd "
         f"-/run/systemd/resolve/io.systemd.Resolve -/run/user/{uid}/bus"),
    ]
    deny_net = "--property=RestrictNamespaces=~net"
    probes.verify_direct([
        *service, deny_net, f"--property=BindReadOnlyPaths={binds}",
        "--wait", "--pipe", "--quiet", "--",
    ])
    # Chrome's sandbox creates an empty child network namespace for renderers.
    # It can create namespaces, but cannot join one with setns.
    service.append("--property=SystemCallFilter=~setns:EPERM" if target == "chrome" else deny_net)
    if session.x11_socket:
        # The abstract X11 socket belongs to the host network namespace.
        # Expose only the selected filesystem socket inside PrivateTmp.
        binds += f" {session.x11_socket}"
    service.append(f"--property=BindReadOnlyPaths={binds}")
    run(
        [
            *service,
            "--unit=" + _unit(name),
            "--property=StandardOutput=null",
            "--property=StandardError=null",
            f"--property=RuntimeDirectory={name}",
            "--property=RuntimeDirectoryMode=0700",
            ("--property=ExecStopPost=+/usr/bin/systemctl --no-block start "
             f"vpn-manager-direct-cleanup@{name}.service"),
            *(f"--setenv={entry}" for entry in session.environment),
            "--setenv=DBUS_SESSION_BUS_ADDRESS=disabled:",
            "--",
            *_app_command(target, name),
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
    remove_forwarding(name)
    (config.RUNTIME_DIR / "direct.json").unlink(missing_ok=True)


def running(name: str) -> bool:
    return systemd.service_state(_unit(name)) not in {"inactive", "failed"}


def matches(target: str) -> bool:
    return config.read_json(config.RUNTIME_DIR / "direct.json")["target"] == target
