"""Transient applications with private resolvers and IPv4-only veth links."""

import json
import pwd
import re
import shlex
import stat
import time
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
APP_POOL = IPv4Network("198.19.240.0/20")
APP_NAME = re.compile(r"vpd[0-3][0-9a-f]{11}")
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
                directory.st_uid != uid
                or not stat.S_ISDIR(directory.st_mode)
                or directory.st_mode & 0o077
                or socket.st_uid != uid
                or not stat.S_ISSOCK(socket.st_mode)
            ):
                raise ValueError
            return Desktop(
                (f"XDG_RUNTIME_DIR={runtime}", f"WAYLAND_DISPLAY={wayland}", "MOZ_ENABLE_WAYLAND=1")
            )
        match = X11_DISPLAY.fullmatch(display)
        if match is None:
            raise ValueError
        socket_path = X11_DIR / ("X" + match["number"])
        directory = X11_DIR.lstat()
        socket = socket_path.lstat()
        authority = Path(
            environment.get("XAUTHORITY") or (Path(pwd.getpwuid(uid).pw_dir) / ".Xauthority")
        )
        if not authority.is_absolute() or not str(authority).isprintable():
            raise ValueError
        cookie = authority.stat()
        if (
            directory.st_uid != 0
            or not stat.S_ISDIR(directory.st_mode)
            or not directory.st_mode & stat.S_ISVTX
            or socket.st_uid not in (0, uid)
            or not stat.S_ISSOCK(socket.st_mode)
            or cookie.st_uid != uid
            or not stat.S_ISREG(cookie.st_mode)
            or cookie.st_mode & 0o077
            or not cookie.st_mode & stat.S_IRUSR
        ):
            raise ValueError
        return Desktop(
            (
                f"DISPLAY={display.removeprefix('unix')}",
                f"XAUTHORITY={authority}",
                "MOZ_ENABLE_WAYLAND=0",
                "GDK_BACKEND=x11",
            ),
            socket_path,
        )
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


def app_addresses(name: str) -> tuple[str, str]:
    if not APP_NAME.fullmatch(name):
        raise VpnError("Invalid installed-app namespace.")
    base = APP_POOL.network_address + 4 * int(name[3:6], 16)
    return str(base + 1), str(base + 2)


def _app_marker(name: str) -> Path:
    return config.RUNTIME_DIR / (name + ".app.json")


def installed_apps() -> dict[str, str]:
    apps = {}
    for path in sorted(config.RUNTIME_DIR.glob("vpd*.app.json")):
        name = path.name.removesuffix(".app.json")
        record = config.read_json(path)
        if (
            not APP_NAME.fullmatch(name)
            or not isinstance(record, dict)
            or not isinstance(record.get("target"), str)
        ):
            raise VpnError("Invalid installed-app namespace state.")
        apps[name] = record["target"]
    if len({app_addresses(name)[1] for name in apps}) != len(apps):
        raise VpnError("Duplicate installed-app link.")
    return apps


def allocate_app() -> str:
    busy = {int(name[3:6], 16) for name in installed_apps()}
    for slot in range(APP_POOL.num_addresses // 4):
        if slot not in busy:
            return f"vpd{slot:03x}" + uuid.uuid4().hex[:9]
    raise BusyError("No free Direct app link.")


def _unit(name: str) -> str:
    return f"vpn-manager-{name}.service"


def verified_gateways(app: str | None, apps: tuple[str, ...]) -> dict[str, str]:
    """Only live sessions with the original namespace and host veth may own a route."""
    gateways = {name: app_addresses(name)[0] for name in apps}
    if app:
        gateways[app] = GATEWAY
    if gateways and (app != interface() or set(apps) != installed_apps().keys()):
        raise VpnError("Direct sessions changed during verification.")
    for name in gateways:
        marker = config.read_json(config.RUNTIME_DIR / (name + ".json"))
        alias = marker.get("alias") if isinstance(marker, dict) else None
        links = main_network.rows(["ip", "-j", "-d", "link", "show", "dev", name])
        if not (
            isinstance(alias, str)
            and re.fullmatch(r"vpn-manager-[0-9a-f]{32}", alias)
            and namespace.namespace_exists(name)
            and systemd.service_state(_unit(name)) == "active"
            and links
            and len(links) == 1
            and links[0].get("ifname") == name
            and links[0].get("ifalias") == alias
            and isinstance(links[0].get("flags"), list)
            and "UP" in links[0]["flags"]
            and isinstance(links[0].get("linkinfo"), dict)
            and links[0]["linkinfo"].get("info_kind") == "veth"
        ):
            raise VpnError("Cannot verify the active Direct link.")
    return gateways


def _resolver(uplinks: tuple[str, ...], link: str = LINK) -> tuple[str, str]:
    routes = main_network.rows(["ip", "-j", "-4", "route", "show", "table", "main"])
    try:
        conflict = not routes or any(
            IPv4Network(r["dst"]).overlaps(IPv4Network(link, strict=False))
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
            or address in APP_POOL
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
            str(_binary(target)),
            f"--user-data-dir=/run/{name}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
    return [str(_binary(target)), "--no-remote", "--profile", f"/run/{name}"]


def prepare(
    target: str,
    uplinks: tuple[str, ...],
    environment: dict[str, str],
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


def prepare_app(
    uplinks: tuple[str, ...],
    environment: dict[str, str],
) -> tuple[str, int, str, str, Desktop]:
    uid = config.owner_uid()
    if FORWARDING.read_text().strip() != "1":
        raise VpnError("Direct requires existing IPv4 forwarding. Host settings unchanged.")
    session = desktop(uid, environment)
    name = allocate_app()
    uplink, dns = _resolver(uplinks, app_addresses(name)[0] + "/30")
    return name, uid, dns, uplink, session


def create_app(name: str, dns: str, target: str) -> None:
    if namespace.resources_present(name) or name in installed_apps():
        raise BusyError("Direct namespace already in use.")
    gateway, peer = app_addresses(name)
    config.write_json(_app_marker(name), {"target": target})
    namespace.create_direct(name, gateway, peer, dns)


def _forwarding_journal(name: str | None = None) -> Path:
    return config.STATE_DIR / (f"direct-forward-{name}.json" if name else "direct-forward.json")


def _journals() -> list[Path]:
    return [_forwarding_journal(), *sorted(config.STATE_DIR.glob("direct-forward-vpd*.json"))]


def _forward_record(journal: Path) -> tuple[str, str, bool]:
    record = config.read_json(journal)
    if (
        not isinstance(record, dict)
        or set(record) != {"name", "uplink"}
        or not all(isinstance(value, str) for value in record.values())
    ):
        raise VpnError("Invalid Direct forwarding journal.")
    name, uplink = record["name"], record["uplink"]
    installed = journal != _forwarding_journal()
    if installed and (not APP_NAME.fullmatch(name) or journal != _forwarding_journal(name)):
        raise VpnError("Invalid Direct forwarding journal.")
    return name, uplink, installed


def _forward_chain() -> list[str]:
    entries = main_network.nft_objects(["list", "chains"])
    if entries is None:
        raise VpnError("Cannot inspect the Direct forwarding firewall.")
    if not any(
        chain.get("family") == "ip"
        and chain.get("table") == "filter"
        and chain.get("name") == "FORWARD"
        for entry in entries
        if (chain := entry.get("chain"))
    ):
        return []
    return _iptables("-S", "FORWARD").stdout.decode("ascii", "replace").splitlines()


def _iptables(*args: str, check: bool = True):
    return run(["iptables-nft", "-w", "3", *args], check=check)


def _forward_rules(name: str, uplink: str, installed: bool = False) -> tuple[list[str], list[str]]:
    if not NAME.fullmatch(name) or not UPLINK.fullmatch(uplink) or uplink == name:
        raise VpnError("Invalid Direct forwarding ownership.")
    peer = app_addresses(name)[1] if installed else PEER
    tag = ["-m", "comment", "--comment", f"vpn-manager-direct-{name}", "-j", "ACCEPT"]
    return (
        [
            "-i",
            name,
            "-o",
            uplink,
            "-s",
            peer + "/32",
            "-m",
            "conntrack",
            "--ctstate",
            "NEW,ESTABLISHED,RELATED",
            *tag,
        ],
        [
            "-i",
            uplink,
            "-o",
            name,
            "-d",
            peer + "/32",
            "-m",
            "conntrack",
            "--ctstate",
            "ESTABLISHED,RELATED",
            "--ctdir",
            "REPLY",
            *tag,
        ],
    )


def _change_forward_rules(action: str, rules: list[list[str]]) -> None:
    if rules:
        lines = ["*filter", *(shlex.join([action, "FORWARD", *rule]) for rule in rules), "COMMIT"]
        run(
            ["iptables-nft-restore", "--wait", "3", "--noflush"],
            data=("\n".join(lines) + "\n").encode("ascii"),
        )


def allow_forwarding(name: str, uplink: str, *, installed: bool = False) -> None:
    """Add an exception to the known Docker default drop, after all its jumps."""
    rules = _forward_rules(name, uplink, installed)
    journal = _forwarding_journal(name if installed else None)
    owned = name in installed_apps() if installed else interface() == name
    if not namespace.namespace_exists(name) or not owned or journal.exists():
        raise VpnError("Cannot verify ownership of Direct forwarding.")
    before = _forward_chain()
    docker = ["-P FORWARD DROP", "-A FORWARD -j DOCKER-USER", "-A FORWARD -j DOCKER-FORWARD"]
    if before[:3] != docker:
        return
    remainder = before[4:] if before[3:4] == ["-A FORWARD -j ts-forward"] else before[3:]
    for sibling in _journals():
        if not sibling.exists():
            continue
        other, device, saved_app = _forward_record(sibling)
        tag = f"--comment vpn-manager-direct-{other} "
        lines = [line for line in remainder if tag in line]
        if len(lines) != 2 or any(
            _iptables("-C", "FORWARD", *rule, check=False).returncode
            for rule in _forward_rules(other, device, saved_app)
        ):
            raise VpnError("Cannot verify existing Direct forwarding.")
        remainder = [line for line in remainder if line not in lines]
    if remainder:
        return
    user = _iptables("-S", "DOCKER-USER").stdout.decode("ascii", "replace").splitlines()
    if user not in (["-N DOCKER-USER"], ["-N DOCKER-USER", "-A DOCKER-USER -j RETURN"]):
        return
    config.write_json(journal, {"name": name, "uplink": uplink})
    _change_forward_rules("-A", list(rules))
    after = _forward_chain()
    if after[:-2] != before or any(
        _iptables("-C", "FORWARD", *rule, check=False).returncode for rule in rules
    ):
        raise VpnError("Direct forwarding changed during launch.")


def remove_forwarding(name: str | None = None, *, installed: bool = False) -> None:
    """Recover the exact rules recorded before mutation, even without /run."""
    journal = _forwarding_journal(name if installed else None)
    if not journal.exists():
        return
    saved, uplink, saved_app = _forward_record(journal)
    if name is not None and name != saved:
        raise VpnError("Invalid Direct forwarding journal.")
    rules = _forward_rules(saved, uplink, saved_app)
    if _forward_chain():
        installed = []
        for rule in rules:
            result = _iptables("-C", "FORWARD", *rule, check=False)
            if result.returncode == 0:
                installed.append(rule)
            elif result.returncode != 1:
                raise VpnError("Cannot verify Direct forwarding cleanup.")
        _change_forward_rules("-D", installed)
        if any(f"vpn-manager-direct-{saved}" in line for line in _forward_chain()):
            raise VpnError("Direct forwarding rules are still present.")
    journal.unlink()
    config.sync_directory(journal.parent)


def clear_stale_forwarding() -> None:
    active = installed_apps()
    for journal in _journals():
        if journal.exists():
            name, _, installed = _forward_record(journal)
            if (installed and name not in active) or (not installed and interface() is None):
                remove_forwarding(name, installed=installed)


def launch(
    name: str,
    uid: int,
    target: str,
    session: Desktop,
    *,
    command: list[str] | None = None,
    app_environment: dict[str, str] | None = None,
) -> None:
    installed = command is not None
    if not installed:
        application(target)
    if (
        not NAME.fullmatch(name)
        or uid <= 0
        or uid != config.owner_uid()
        or not namespace.namespace_exists(name)
    ):
        raise VpnError("Direct user or namespace could not be verified.")
    # systemd applies the namespace, mounts and UID before exec.
    resolver = config.RUNTIME_DIR / (name + ".dns") / "resolv.conf"
    binds = f"{resolver}:/etc/resolv.conf {NSS}:/etc/nsswitch.conf"
    service = [
        "systemd-run",
        "--collect",
        "--service-type=exec",
        f"--uid={uid}",
        "--property=NoNewPrivileges=yes",
        "--property=PrivateTmp=yes",
        "--property=KillMode=control-group",
        f"--property=NetworkNamespacePath={namespace.NETNS_DIR / name}",
        (
            "--property=InaccessiblePaths=-/run/dbus -/run/nscd "
            f"-/run/systemd/resolve/io.systemd.Resolve -/run/user/{uid}/bus "
            f"-/run/user/{uid}/systemd/private"
        ),
    ]
    deny_net = "--property=RestrictNamespaces=~net"
    probes.verify_direct(
        [
            *service,
            deny_net,
            f"--property=BindReadOnlyPaths={binds}",
            "--wait",
            "--pipe",
            "--quiet",
            "--",
        ]
    )
    # Chrome's sandbox creates an empty child network namespace for renderers.
    # It can create namespaces, but cannot join one with setns.
    service.append(
        "--property=SystemCallFilter=~setns:EPERM" if installed or target == "chrome" else deny_net
    )
    if session.x11_socket:
        # The abstract X11 socket belongs to the host network namespace.
        # Expose only the selected filesystem socket inside PrivateTmp.
        binds += f" {session.x11_socket}"
    service.append(f"--property=BindReadOnlyPaths={binds}")
    arguments = (
        _app_command(target, name)
        if command is None
        else [
            "/usr/bin/python3",
            "-IB",
            "/usr/local/lib/vpn-manager/vpn_manager/linux/direct_exec.py",
        ]
    )
    launch_file = config.RUNTIME_DIR / (name + ".launch")
    if installed:
        service.extend(
            (
                f"--property=StandardInput=file:{launch_file}",
                "--property=ExitType=cgroup",
            )
        )
        config.write_file(launch_file, json.dumps([command, app_environment]))
    try:
        run(
            [
                *service,
                "--unit=" + _unit(name),
                "--property=StandardOutput=null",
                "--property=StandardError=null",
                f"--property=RuntimeDirectory={name}",
                "--property=RuntimeDirectoryMode=0700",
                (
                    "--property=ExecStopPost=+/usr/bin/systemctl --no-block start "
                    f"vpn-manager-direct-cleanup@{name}.service"
                ),
                *(f"--setenv={entry}" for entry in session.environment),
                *(
                    [f"--setenv=XDG_RUNTIME_DIR={USER_RUNTIME / str(uid)}"]
                    if installed and (USER_RUNTIME / str(uid)).is_dir()
                    else []
                ),
                "--setenv=DBUS_SESSION_BUS_ADDRESS=disabled:",
                "--",
                *arguments,
            ]
        )
    finally:
        if installed:
            # ExecStopPost also opens StandardInput. Keep an empty file until cleanup.
            config.write_file(launch_file, "")
    if installed:
        # Wait for the bootstrap to exec and allow immediate hand-offs to exit.
        time.sleep(0.5)
        result = run(["systemctl", "show", "-p", "MainPID", "--value", _unit(name)])
        pid = result.stdout.strip().decode("ascii")
        try:
            if not pid.isdecimal() or int(pid) <= 0:
                raise OSError
            process = Path("/proc") / pid
            if (
                (process / "ns/net").stat().st_ino != (namespace.NETNS_DIR / name).stat().st_ino
                or process.stat().st_uid != uid
                or b"direct_exec.py" in (process / "cmdline").read_bytes()
            ):
                raise OSError
        except OSError:
            raise VpnError("Direct app exited or handed off to another process.") from None
    if systemd.service_state(_unit(name)) != "active":
        raise VpnError("Direct application did not start.")


def stop(name: str, *, installed: bool = False) -> None:
    owned = name in installed_apps() if installed else interface() == name
    if not owned:
        raise VpnError("Direct namespace ownership changed.")
    if running(name):
        systemd.change_services("stop", _unit(name))
    namespace.remove_namespace(name)
    if installed:
        remove_forwarding(name, installed=True)
        _app_marker(name).unlink(missing_ok=True)
        (config.RUNTIME_DIR / (name + ".launch")).unlink(missing_ok=True)
    else:
        remove_forwarding(name)
        (config.RUNTIME_DIR / "direct.json").unlink(missing_ok=True)


def running(name: str) -> bool:
    return systemd.service_state(_unit(name)) not in {"inactive", "failed"}


def matches(target: str) -> bool:
    return config.read_json(config.RUNTIME_DIR / "direct.json")["target"] == target
