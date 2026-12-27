import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager import admin, cli, config
from vpn_manager.linux import commands, inspection, main_guard, main_network, namespace, systemd
from vpn_manager.linux.wireguard import TRANSPORT_MARK
from vpn_manager.services.profiles import ProfileStore
from vpn_manager.wg_config import parse_wireguard

RULES = [
    {"priority": 0, "src": "all", "table": "local", "protocol": "kernel"},
    {"priority": 32766, "src": "all", "table": "main", "protocol": "kernel"},
]
ROUTES4 = ("ip", "-j", "-4", "route", "show", "table", "all")
ROUTES6 = ("ip", "-j", "-6", "route", "show", "table", "all")
RULES4 = ("ip", "-j", "-4", "rule", "show")
LINKS = ("ip", "-j", "-d", "link", "show")
FIREWALL = ("nft", "-j", "list", "ruleset")
SOCKETS = ("ss", "-H", "-n", "-t", "-a", "-p")
TAILSCALE = (
    "systemctl",
    "list-units",
    "--all",
    "--plain",
    "--no-legend",
    "tailscaled.service",
)
NFTABLES_SERVICE = (
    "systemctl",
    "show",
    "--property=LoadState,ActiveState,UnitFileState",
    "nftables.service",
)
BOOT_REQUIRES = ("systemctl", "show", "--property=Requires", "--value", "network-pre.target")
BOOT_ENABLED = ("systemctl", "is-enabled", "--quiet", systemd.RECOVERY_BOOT_UNIT)
RESOLVED = ("systemctl", "show", "--property=ActiveState", "--value", "systemd-resolved.service")
PROXY_MARK = ("ip", "netns", "exec", "vpm-proxy", "wg", "show", "vpm-proxy", "fwmark")
PUBLIC_KEYS = ("wg", "show", "all", "public-key")
PROXY_KEYS = ("ip", "netns", "exec", "vpm-proxy", *PUBLIC_KEYS)
ENDPOINT = ("ip", "-j", "-4", "route", "get", "fibmatch", "198.51.100.10")
DEFAULT_ROUTE = {"dst": "default", "dev": "test-eth", "gateway": "10.0.2.1"}
LAN_ROUTE = {"dst": "10.0.2.0/24", "dev": "test-eth", "protocol": "kernel", "scope": "link"}
HOST_LINKS = [{"ifname": "lo", "link_type": "loopback"}, {"ifname": "test-eth"}]


class MainPreviewTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runtime = self.workspace / "run"
        self.state = self.workspace / "state"
        self.resolver = self.workspace / "resolv.conf"
        self.lock = self.runtime / "changes.lock"
        self.store = ProfileStore(self.workspace / "profiles")
        for path in (self.runtime, self.state, self.store.directory):
            path.mkdir()
        self.resolver.write_text("nameserver 127.0.0.53\n", encoding="ascii")
        self.data = wireguard_fixture(endpoint="198.51.100.10:51820")
        self.profile = self.store.add("primary", self.data, "Test profile", None)
        self.store.add("proxy", wireguard_fixture(2), "", "1081")
        self.enterContext(
            patch.multiple(
                config,
                RUNTIME_DIR=self.runtime,
                LOCK_FILE=self.lock,
                STATE_DIR=self.state,
                SETTINGS_FILE=self.workspace / "settings.json",
            )
        )
        self.enterContext(
            patch.multiple(
                namespace,
                NETNS_DIR=self.workspace / "netns",
                NETNS_CONFIG_DIR=self.workspace / "etc-netns",
            )
        )
        self.enterContext(patch.object(inspection, "RESOLVER_FILE", self.resolver))
        self.enterContext(patch.object(main_network, "LEGACY_TABLES", (self.workspace / "legacy",)))
        units = self.workspace / "units"
        units.mkdir()
        guard = units / systemd.RECOVERY_BOOT_UNIT
        guard.touch()
        for manager in ("NetworkManager", "systemd-networkd"):
            directory = units / f"{manager}.service.requires"
            directory.mkdir()
            (directory / guard.name).symlink_to(guard)
        self.enterContext(patch.object(systemd, "UNIT_DIR", units))
        self.rp_filter = self.workspace / "rp_filter"
        for name in ("all", "test-eth"):
            directory = self.rp_filter / name
            directory.mkdir(parents=True)
            (directory / "rp_filter").write_text("2\n", encoding="ascii")
        self.enterContext(patch.object(main_guard, "RP_FILTER_DIR", self.rp_filter))
        self.enterContext(patch.object(admin, "ProfileStore", return_value=self.store))
        self.enterContext(patch.object(admin.os, "geteuid", return_value=0))
        self.enterContext(patch.dict("os.environ", {"SUDO_UID": "1000"}))
        self.enterContext(patch.object(config, "owner_uid", return_value=1000))
        self.bridge = self.enterContext(
            patch.object(cli, "_call_admin", side_effect=self.call_admin)
        )
        self.commands = self.enterContext(
            patch.object(
                commands.subprocess,
                "run",
                side_effect=self.run_command,
            )
        )
        self.enterContext(patch.object(commands, "executable", lambda program: program))
        self.enterContext(patch.object(inspection, "executable", lambda program: program))
        self.responses = {
            ROUTES4: [DEFAULT_ROUTE, LAN_ROUTE],
            ROUTES6: [{"dst": "::1", "table": "local", "type": "local", "dev": "lo"}],
            ("ip", "-j", "-4", "route", "show", "table", "main"): [DEFAULT_ROUTE, LAN_ROUTE],
            ("ip", "-j", "-6", "route", "show", "table", "main"): [],
            RULES4: [*RULES, {"priority": 32767, "src": "all", "table": "default"}],
            ("ip", "-j", "-6", "rule", "show"): RULES,
            LINKS: HOST_LINKS,
            FIREWALL: {"nftables": [{"metainfo": {"json_schema_version": 1}}]},
            SOCKETS: "",
            TAILSCALE: "",
            NFTABLES_SERVICE: "LoadState=not-found\nActiveState=inactive",
            ENDPOINT: [DEFAULT_ROUTE],
            BOOT_REQUIRES: systemd.RECOVERY_BOOT_UNIT,
            BOOT_ENABLED: "",
            RESOLVED: "active",
            ("wg", "pubkey"): self.profile.key_id,
            PUBLIC_KEYS: "",
            PROXY_KEYS: f"vpm-proxy\t{self.store.get('proxy').key_id}\n",
        }

    def run_command(self, arguments, **kwargs):
        self.assertIn(tuple(arguments), self.responses)
        self.assertLessEqual(kwargs["timeout"], 10)
        output = self.responses[tuple(arguments)]
        if output is None:
            return CompletedProcess(arguments, 1, b"", b"private diagnostic")
        if not isinstance(output, str):
            output = json.dumps(output)
        return CompletedProcess(arguments, 0, output.encode(), b"")

    @staticmethod
    def call_admin(arguments, data):
        if data is not None:
            raise AssertionError("Preview passed input to the admin command")
        capture = io.StringIO()
        with patch.object(sys, "argv", ["admin", *arguments]), contextlib.redirect_stdout(capture):
            code = admin.main()
        result = json.loads(capture.getvalue())
        if result.pop("schema_version") != 1:
            raise AssertionError("Unexpected admin JSON version")
        return result, code

    def run_cli(self, code=0, profile="primary", flags=("--dry-run", "--json")):
        output, errors = io.StringIO(), io.StringIO()
        original_open = Path.open

        def read_only(path, mode="r", *args, **kwargs):
            self.assertIn(mode, {"r", "rb"})
            self.assertTrue(path.is_relative_to(self.workspace))
            return original_open(path, mode, *args, **kwargs)

        with (
            patch.object(Path, "open", read_only),
            patch.object(
                Path, "mkdir", side_effect=AssertionError("Unexpected directory creation")
            ),
            patch.object(Path, "unlink", side_effect=AssertionError("Unexpected file removal")),
            patch.object(config, "write_file", side_effect=AssertionError("Unexpected file write")),
            patch("socket.create_connection", side_effect=AssertionError("Unexpected connection")),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(errors),
        ):
            self.assertEqual(cli.main(["main", profile, *flags]), code)
        if "--json" in flags:
            self.assertEqual(errors.getvalue(), "")
            value = json.loads(output.getvalue())
            self.assertEqual(value["schema_version"], 1)
            return value
        return output.getvalue() + errors.getvalue()

    def test_saved_direct_conflicts_block_preview(self):
        self.responses[("ip", "-j", "-4", "route", "show", "table", "main")] = [
            DEFAULT_ROUTE,
            {"dst": "172.18.0.0/16", "dev": "docker0", "protocol": "kernel"},
        ]
        for address in ("10.20.0.1", "10.20.0.2", "198.51.100.10", "172.18.1.2"):
            with self.subTest(address=address):
                config.write_json(
                    self.state / "exclusions.json",
                    {"next_id": 2, "rules": [{"id": 1, "type": "ip", "target": address}]},
                )
                report = self.run_cli(code=1)
                self.assertEqual(report["preview_state"], "blocked")
                self.assertEqual(report["reasons"][0]["check"], "direct")

    def test_fresh_automatic_preview_verifies_private_uplink_and_warns(self):
        config.write_json(config.SETTINGS_FILE, {"owner_uid": 1000, "public_access": "automatic"})
        self.responses[("ip", "-j", "-d", "-4", "rule", "show")] = RULES
        addresses = ("ip", "-j", "-4", "address", "show", "dev", "test-eth")
        self.responses[addresses] = [
            {
                "ifname": "test-eth",
                "addr_info": [
                    {"local": "10.0.2.15", "scope": "global", "family": "inet"},
                    {"local": "10.0.2.16", "scope": "global", "family": "inet"},
                ],
            }
        ]
        report = self.run_cli()
        self.assertEqual(report["public_access"], "automatic")
        self.assertIn("TCP and UDP", report["warning"])
        self.responses[addresses] = []
        self.assertEqual(self.run_cli(code=1)["reasons"][0]["check"], "guard")

    def test_supported_preview_lists_impacts_without_writes_or_active_proxy_checks(self):
        self.responses[LINKS] = [
            *HOST_LINKS,
            {"ifname": "docker0", "linkinfo": {"info_kind": "bridge"}},
            {"ifname": "veth1", "linkinfo": {"info_kind": "veth", "info_slave_kind": "bridge"}},
        ]
        self.responses[SOCKETS] = (
            'LISTEN 0 128 0.0.0.0:2222 0.0.0.0:* users:(("sshd",pid=9,fd=3))\n'
        )
        result = self.run_cli()
        self.assertIs(result["dry_run"], True)
        self.assertEqual(result["preview_state"], "available")
        self.assertEqual(result["kill_switch"], "off")
        self.assertIn("original public IP", result["warning"])
        self.assertEqual(result["reasons"], [])
        self.assertEqual(
            result["impact"],
            {
                "host": "Main tunnel, default network if the tunnel fails",
                "dns": "Use profile DNS through tunnel",
                "ipv6": "Block internet IPv6 while connected",
                "docker_bridge": "Main tunnel, default network if the tunnel fails",
                "ssh": "Keep existing listeners and access",
                "tailscale": "No service or interface detected",
                "proxy": "Keep 1 SOCKS5 profile(s) isolated",
            },
        )
        self.assertEqual(self.store.get("proxy").port, 1081)
        self.assertEqual(list(self.runtime.iterdir()), [])
        self.assertEqual(list(self.state.iterdir()), [])
        for secret in (self.profile.wireguard.private_key, "198.51.100.10", "2222", "test-eth"):
            self.assertNotIn(secret, json.dumps(result))
        terminal = self.run_cli(flags=("--dry-run", "--no-color"))
        self.assertIn("primary  Main VPN preview", terminal)
        self.assertIn("Docker bridge  Main tunnel", terminal)
        self.assertIn("Kill Switch  Off", terminal)
        self.assertIn("original public IP", terminal)
        self.assertIn("No changes applied.", terminal)
        self.assertNotIn("Local checks", terminal)
        verbose = self.run_cli(flags=("--dry-run", "--verbose"))
        self.assertIn("Local checks", verbose)

    def test_preview_checks_private_key_of_running_profile(self):
        namespace.NETNS_DIR.mkdir()
        proxy = namespace.NETNS_DIR / "vpm-proxy"
        proxy.touch()
        config.write_json(self.runtime / "vpm-proxy.json", {"namespace": proxy.stat().st_ino})
        self.responses[PROXY_MARK] = TRANSPORT_MARK

        message = "Private key is already active on proxy."
        with patch.dict(self.responses, {PROXY_KEYS: f"vpm-proxy\t{self.profile.key_id}\n"}):
            blocked = self.run_cli(code=1)
            self.assertEqual(blocked["preview_state"], "blocked")
            self.assertEqual(blocked["checks"]["private_key"], "blocked")
            self.assertEqual(
                blocked["reasons"],
                [
                    {"check": "private_key", "state": "blocked", "message": message},
                ],
            )
            terminal = self.run_cli(code=1, flags=("--dry-run", "--no-color"))
            self.assertIn(message, terminal)
            self.assertNotIn(self.profile.wireguard.private_key, json.dumps(blocked) + terminal)

        available = self.run_cli()
        self.assertEqual(available["preview_state"], "available")
        self.assertEqual(available["checks"]["private_key"], "ready")
        self.assertEqual(available["reasons"], [])

    def test_ipv6_is_planned_through_tunnel_when_profile_covers_it(self):
        source = wireguard_fixture(3, endpoint="198.51.100.10:51820")
        source = source.replace(b"Address =", b"Address = fd42::2/128,")
        source = source.replace(b"AllowedIPs =", b"AllowedIPs = ::/0,")
        config_text = parse_wireguard(source).without_private_key()
        self.store.add("dual-stack", config_text.encode(), "", None, stored_key="primary")
        result = self.run_cli(profile="dual-stack")
        self.assertEqual(result["impact"]["ipv6"], "Use tunnel IPv6")

    def test_refuses_requests_without_full_dry_run_flag_at_both_entry_points(self):
        self.assertIn("--dry-run", self.run_cli(code=2, flags=("--json",))["message"])
        self.run_cli(code=2, flags=("--dry", "--json"))
        self.bridge.assert_not_called()
        self.assertEqual(self.call_admin(["main", "primary"], None)[1], 2)
        self.commands.assert_not_called()

    def test_owner_and_profile_errors_do_not_run_host_inspection(self):
        self.assertIn("without a SOCKS5", self.run_cli(code=2, profile="proxy")["message"])
        self.assertIn("tidak ditemukan", self.run_cli(code=2, profile="missing")["message"])
        with patch.dict("os.environ", {"SUDO_UID": "1001"}):
            self.run_cli(code=3)
        self.commands.assert_not_called()

    def test_recovery_and_profile_markers_block_preview(self):
        for path, code in (
            (self.state / "recovery.json", 4),
            (self.state / "recovery-test.marker", 4),
            (self.store.directory / "proxy.previous.json", 4),
            (self.runtime / "vpm-primary.json", 1),
            (self.runtime / "primary.wanted", 1),
        ):
            with self.subTest(path=path.name):
                path.write_text("fixture", encoding="ascii")
                self.assertIn("message", self.run_cli(code=code))
                self.assertEqual(path.read_text(), "fixture")
                path.unlink()
        self.commands.assert_not_called()

    def test_existing_writer_locks_block_without_inspections(self):
        for lock in (self.lock, self.state / "recovery.lock"):
            with self.subTest(lock=lock.name), config.change_lock(lock):
                self.run_cli(code=4)
        self.commands.assert_not_called()

    def test_route_and_mark_conflicts(self):
        fixtures = [
            (ROUTES4, [DEFAULT_ROUTE, {**DEFAULT_ROUTE, "dev": "tun1"}]),
            (ROUTES4, [DEFAULT_ROUTE, {"dst": "0.0.0.0/1", "dev": "tun1"}]),
            (ROUTES4, [DEFAULT_ROUTE, {"dst": "10.20.0.0/24", "dev": "docker0"}]),
            (ROUTES4, [DEFAULT_ROUTE, {"dst": "10.20.0.1/32", "dev": "docker0"}]),
            (ROUTES6, [{"dst": "default", "table": "other", "dev": "tun1"}]),
            (RULES4, [*RULES, {"priority": 42, "src": "all", "table": "main", "fwmark": 99}]),
        ]
        for command, reply in fixtures:
            with self.subTest(reply=reply), patch.dict(self.responses, {command: reply}):
                result = self.run_cli(code=1)
                self.assertEqual(result["preview_state"], "blocked")
                self.assertEqual(result["checks"]["host_routes"], "conflict")

    def test_blocks_unverified_remote_access_and_firewall_compatibility(self):
        self.responses[SOCKETS] = (
            'ESTAB 0 0 192.0.2.2:2222 192.0.2.3:40022 users:(("sshd-session",pid=9,fd=3))'
        )
        self.responses[TAILSCALE] = "tailscaled.service loaded active running Tailscale"
        self.responses[FIREWALL] = {"nftables": [{"flowtable": {"name": "fast", "family": "inet"}}]}
        result = self.run_cli(code=1)
        self.assertEqual(
            {reason["check"] for reason in result["reasons"]},
            {"firewall", "ssh", "tailscale"},
        )
        self.assertNotIn("192.0.2.", json.dumps(result))

    def test_conflicts_with_existing_interface_or_endpoint_path(self):
        with patch.dict(self.responses, {LINKS: [*HOST_LINKS, {"ifname": "vpm-primary"}]}):
            self.assertIn("already in use", self.run_cli(code=1)["message"])
        self.responses[ENDPOINT] = [{**DEFAULT_ROUTE, "dev": "different-uplink"}]
        self.assertEqual(self.run_cli(code=1)["checks"]["endpoint"], "conflict")

    def test_public_nondefault_uplink_route_blocks_preview_and_apply(self):
        self.responses[ROUTES4].append({**DEFAULT_ROUTE, "dst": "93.184.215.0/24"})
        preview = self.run_cli(code=1)
        self.assertEqual(preview["checks"]["host_routes"], "conflict")
        applied, code = self.call_admin(["main", "primary", "--apply", "--json"], None)
        self.assertEqual(code, 1)
        self.assertEqual(applied["message"], preview["reasons"][0]["message"])

    def test_unapproved_default_gateway_blocks_preview_and_apply(self):
        for default in (
            dict(DEFAULT_ROUTE, gateway="192.0.2.1"),
            dict(DEFAULT_ROUTE, gateway="10.1.2.1"),
            dict(DEFAULT_ROUTE, flags=["onlink"]),
            {"dst": "default", "dev": "test-eth"},
        ):
            with (
                self.subTest(default=default),
                patch.dict(
                    self.responses,
                    {
                        ROUTES4: [default, LAN_ROUTE],
                    },
                ),
            ):
                preview = self.run_cli(code=1)
                self.assertEqual(preview["checks"]["host_routes"], "gateway_unsupported")
                applied, code = self.call_admin(["main", "primary", "--apply", "--json"], None)
                self.assertEqual(code, 1)
                self.assertEqual(applied["message"], preview["reasons"][0]["message"])
                self.assertFalse((self.state / "main.json").exists())
                self.assertFalse((self.state / "recovery.json").exists())

    def test_nftables_service_blocks_preview_and_apply(self):
        for active, unit_file in (
            ("active", "enabled"),
            ("inactive", "disabled"),
            ("inactive", "masked-runtime"),
        ):
            with self.subTest(active=active, unit_file=unit_file):
                load = "masked" if unit_file == "masked-runtime" else "loaded"
                self.responses[NFTABLES_SERVICE] = (
                    f"LoadState={load}\nActiveState={active}\nUnitFileState={unit_file}"
                )
                report = self.run_cli(code=1)
                self.assertIn("nftables.service", report["reasons"][0]["message"])
                apply, code = self.call_admin(["main", "primary", "--apply", "--json"], None)
                self.assertEqual(code, 1)
                self.assertEqual(apply["message"], report["reasons"][0]["message"])

    def test_persistently_masked_nftables_service_allows_preview(self):
        self.responses[NFTABLES_SERVICE] = (
            "LoadState=masked\nActiveState=inactive\nUnitFileState=masked"
        )
        self.assertEqual(self.run_cli()["checks"]["firewall"], "compatible")

    def test_reports_other_preconditions_while_nftables_is_still_disabled(self):
        self.responses[NFTABLES_SERVICE] = (
            "LoadState=loaded\nActiveState=inactive\nUnitFileState=disabled"
        )
        self.responses[FIREWALL] = {"nftables": [{"flowtable": {"name": "fast"}}]}
        self.responses[BOOT_REQUIRES] = ""
        self.resolver.write_text("nameserver 127.0.0.54\n", encoding="ascii")
        (self.rp_filter / "all" / "rp_filter").write_text("1\n", encoding="ascii")
        (self.rp_filter / "test-eth" / "rp_filter").write_text("1\n", encoding="ascii")
        namespace.NETNS_DIR.mkdir()
        proxy = namespace.NETNS_DIR / "vpm-proxy"
        proxy.touch()
        config.write_json(self.runtime / "vpm-proxy.json", {"namespace": proxy.stat().st_ino})
        self.responses[PROXY_MARK] = "off"
        report = self.run_cli(code=1)
        self.assertEqual(report["checks"]["firewall"], "service_unsupported")
        self.assertEqual(report["checks"]["firewall_rules"], "unverified")
        self.assertEqual(
            {reason["check"] for reason in report["reasons"]},
            {"firewall", "firewall_rules", "recovery_boot", "dns_stub", "proxy_transport", "guard"},
        )

    def test_disabled_boot_guard_refuses_preview_and_apply(self):
        self.responses[BOOT_ENABLED] = None
        preview = self.run_cli(code=1)
        self.assertEqual(preview["checks"]["recovery_boot"], "blocked")
        self.assertEqual(len(preview["reasons"]), 1)
        applied, code = self.call_admin(["main", "primary", "--apply", "--json"], None)
        self.assertEqual(code, 1)
        self.assertEqual(applied["message"], preview["reasons"][0]["message"])
        self.assertFalse((self.state / "recovery.json").exists())

    def test_missing_and_malformed_observations_are_blockers(self):
        self.resolver.unlink()
        self.responses[ROUTES6] = "invalid JSON"
        self.responses[FIREWALL] = {"nftables": {}}
        self.responses[LINKS] = []
        self.responses[SOCKETS] = None
        result = self.run_cli(code=1)
        self.assertEqual(
            {reason["check"] for reason in result["reasons"] if reason["state"] == "unknown"},
            {"host_routes", "dns", "firewall", "links", "ssh", "tailscale"},
        )
        self.assertNotIn("private diagnostic", json.dumps(result))

    def test_hostname_is_reported_without_resolving_it(self):
        source = wireguard_fixture(3, endpoint="server.example:51820")
        config_text = parse_wireguard(source).without_private_key()
        self.store.add("hostname", config_text.encode(), "", None, stored_key="primary")
        result = self.run_cli(profile="hostname")
        self.assertEqual(result["checks"]["endpoint"], "hostname")
        self.assertTrue(
            all(call.args[0] != list(ENDPOINT) for call in self.commands.call_args_list)
        )

    def test_rejects_tailscale_exit_node_even_with_recognized_mesh_rules(self):
        self.responses[LINKS] = [
            *HOST_LINKS,
            {
                "ifname": "tailscale0",
                "linkinfo": {"info_kind": "tun"},
            },
        ]
        mark = {"src": "all", "fwmark": "0x80000", "fwmask": "0xff0000"}
        self.responses[RULES4] = [
            *RULES,
            {**mark, "priority": 5210, "table": "main"},
            {**mark, "priority": 5230, "table": "default"},
            {**mark, "priority": 5250, "action": "unreachable"},
            {"priority": 5270, "src": "all", "table": "52"},
        ]
        self.responses[ROUTES4] = [
            DEFAULT_ROUTE,
            {
                "dst": "default",
                "table": "52",
                "dev": "tailscale0",
            },
        ]
        result = self.run_cli(code=1)
        self.assertEqual(result["checks"]["tailscale"], "mesh")
        self.assertEqual(result["checks"]["host_routes"], "conflict")


class MeshAdminTests(unittest.TestCase):
    def test_mesh_admin_return_path_must_use_tailscale_interface(self):
        session = "ESTAB 0 0 100.64.10.1:3389 100.64.10.2:49010"
        networks = ("100.64.0.0/10",)
        with (
            patch.object(main_network, "read_lines", return_value=[session]),
            patch.object(main_network, "rows", return_value=[{"dev": "eth0"}]) as route,
        ):
            self.assertEqual(main_network.admin_access(networks, tailscale=True), "in_use")
            route.return_value = [{"dev": "tailscale0"}]
            self.assertEqual(main_network.admin_access(networks, tailscale=True), "preserved")
            route.assert_called_with(["ip", "-j", "-4", "route", "get", "100.64.10.2"])
