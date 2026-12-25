import contextlib
import io
import json
import sys
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager import admin, cli, config
from vpn_manager.errors import InputError, VpnError
from vpn_manager.linux import desktop_apps, direct, main_guard, main_network, namespace, systemd
from vpn_manager.services import exclusions, main_vpn, recovery
from vpn_manager.services.profiles import ProfileStore

NAME = "vpd" + "a" * 12
IP = "203.0.113.10"


class DirectTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.multiple(
                config,
                STATE_DIR=self.root,
                RUNTIME_DIR=self.root,
                LOCK_FILE=self.root / "changes.lock",
            )
        )
        self.store = ProfileStore(self.root)
        self.store.add("primary", wireguard_fixture(), "", None)
        self.enterContext(patch.object(admin, "ProfileStore", return_value=self.store))
        self.enterContext(patch.object(admin, "check_owner"))
        self.enterContext(patch.object(cli, "_call_admin", side_effect=self.admin))
        self.enterContext(patch.object(systemd, "arm_recovery_timer"))
        self.enterContext(patch.object(systemd, "cancel_recovery_timer"))
        self.guard = main_guard.Guard(("eth0",), (("docker0", "172.18.0.0/16"),), True, False)
        self.index = self.enterContext(patch.object(main_guard, "index", return_value=8))
        self.firewall = self.enterContext(patch.object(main_guard, "firewall"))
        self.routes = self.enterContext(patch.object(main_guard, "direct_routes"))
        self.protected = self.enterContext(patch.object(main_guard, "protected", return_value=True))
        self.enterContext(patch.object(main_guard, "routes_match", return_value=True))

    def configure(self):
        state = main_vpn.MainVPN("primary", "a" * 32, "203.0.113.8", self.guard)
        config.write_json(self.root / "main.json", asdict(state))

    @staticmethod
    def admin(arguments, data):
        output = io.StringIO()
        stdin = type("Stdin", (), {"buffer": io.BytesIO(data or b"")})()
        with (
            patch.object(sys, "argv", ["admin", *arguments]),
            patch.object(sys, "stdin", stdin),
            contextlib.redirect_stdout(output),
        ):
            code = admin.main()
        return json.loads(output.getvalue()), code

    def call(self, command, code=0):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = cli.main([*command.split(), "--json"])
        report = json.loads(output.getvalue())
        self.assertEqual(result, code, report)
        self.assertEqual(report["schema_version"], 1)
        return report

    def test_rollback_before_direct_lock_cannot_resurrect_target(self):
        self.configure()
        self.call("exclude add app firefox")
        pending = self.call("exclude add ip " + IP)["transaction_id"]
        original = recovery.main_operation

        def interleave():
            self.assertTrue(recovery.restore_pending(pending))
            self.assertFalse(exclusions.load().destinations())
            return original()

        with patch.object(recovery, "main_operation", interleave):
            self.call("exclude disable 1")
        self.assertEqual(exclusions.load().destinations(), ())
        self.assertFalse(exclusions.load().rules[0].enabled)

    def test_menu_direct_deadline_matches_journal_without_changing_cli_json(self):
        self.configure()
        options = cli.parse_arguments(["exclude", "add", "ip", IP])
        options.menu_role = "exclude"
        report, code = cli._route(options, ["exclude", "add", "ip", IP])
        self.assertEqual(code, 0)
        pending = recovery._read_pending()
        self.assertEqual(report["transaction_id"], pending.transaction_id)
        self.assertEqual(report["deadline_ns"], pending.deadline_ns)
        self.call("rollback " + pending.transaction_id)
        cli_result = self.call("exclude add ip " + IP)
        self.assertNotIn("deadline_ns", cli_result)
        self.call("confirm " + cli_result["transaction_id"])

    def test_permanent_ids_and_display(self):
        self.call("exclude add app firefox")
        self.call("exclude add ip " + IP)
        self.call("exclude add subnet 192.168.1.0/24")
        self.call("exclude disable 03")
        self.call("exclude remove 2")
        self.call("exclude add ip " + IP)
        rules = self.call("exclude list")["exclusions"]
        self.assertEqual([r["id"] for r in rules], [1, 3, 4])
        self.assertFalse(rules[1]["enabled"])
        self.assertTrue(self.call("exclude enable 3")["exclusions"][1]["enabled"])
        self.assertEqual((self.root / "exclusions.json").stat().st_mode & 0o777, 0o600)
        self.firewall.assert_not_called()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(cli.main(["exclude", "list", "--verbose", "--no-color"]), 0)
        for word in ("STATUS", "firefox", "04", "real public IP", "launch"):
            self.assertIn(word, output.getvalue())
        self.assertNotIn("\033", output.getvalue())

    def test_invalid_duplicate_overlapping_or_broad(self):
        self.call("exclude add subnet 10.0.0.0/8")
        self.call("exclude disable 1")
        for target in (
            "subnet 0.0.0.0/0",
            "subnet ::/0",
            "subnet 128.0.0.0/1",
            "subnet 11.0.0.0/8",
            "subnet 10.0.0.0/8",
            "subnet 1.2.3.4/24",
            "ip 10.2.3.4",
            "ip ::1",
            "ip 100.64.0.1",
            "ip 127.0.0.1",
            "ip 1.2.3.4/32",
            "app /tmp/evil",
            "app firefox;id",
        ):
            with self.subTest(target=target):
                self.call("exclude add " + target, 2)
        self.call("exclude remove -1", 2)
        self.assertEqual(len(exclusions.load().rules), 1)

    def test_conflicts_with_main_and_bridge(self):
        self.configure()
        for target in ("10.20.0.1", "10.20.0.2", "203.0.113.8", "172.18.0.5"):
            self.call("exclude add ip " + target, 2)
        self.firewall.assert_not_called()

    def test_apply_confirm_revoke_and_rollback_while_down(self):
        self.configure()
        token = self.call("exclude add ip " + IP)["transaction_id"]
        self.assertEqual(main_vpn.current().guard.destinations, (IP + "/32",))
        self.call("exclude disable 1", 4)
        self.protected.return_value = False
        self.call("confirm " + token, 1)
        self.protected.return_value = True
        self.call("confirm " + token)
        self.index.return_value = None
        self.call("exclude disable 1")
        self.assertEqual(main_vpn.current().guard.destinations, ())
        self.assertTrue(main_vpn.current().guard.track_direct)
        token = self.call("exclude enable 1")["transaction_id"]
        self.assertEqual(self.routes.call_args.args[1].destinations, (IP + "/32",))
        self.assertTrue(recovery.restore_pending(token))
        self.assertFalse(exclusions.load().rules[0].enabled)
        self.assertEqual(self.firewall.call_args.args[0].destinations, ())

    def test_failed_change_restores_and_never_reuses_id(self):
        self.configure()
        self.routes.side_effect = [VpnError("failed"), None]
        self.call("exclude add ip " + IP, 1)
        self.assertEqual(self.firewall.call_args.args[0].destinations, ())
        self.assertEqual(exclusions.load().rules, ())
        self.assertFalse((self.root / "recovery.json").exists())
        self.routes.side_effect = None
        result = self.call("exclude add ip " + IP)
        self.assertEqual(result["exclusions"][0]["id"], 2)
        self.call("rollback " + result["transaction_id"])
        self.assertEqual(exclusions.load().rules, ())

    @patch.object(namespace, "remove_namespace")
    @patch.object(namespace, "create_direct")
    @patch.object(
        direct, "prepare", return_value=(NAME, 1000, "192.168.1.1", "eth0", direct.Desktop(()))
    )
    @patch.object(direct, "launch")
    @patch.object(systemd, "service_state", return_value="inactive")
    def test_same_launcher_and_stop_on_disable(self, service, launch, prepare, create, remove):
        self.call("exclude add app firefox")
        self.configure()
        self.index.return_value = None
        self.call("exclude launch 01")
        self.assertEqual(main_vpn.current().guard.app, NAME)
        service.return_value = "active"
        self.call("run direct firefox", 4)
        with patch.object(systemd, "change_services") as stop:
            self.call("exclude disable 1")
            stop.assert_called_once_with("stop", f"vpn-manager-{NAME}.service")
        remove.assert_called_once_with(NAME)
        self.call("exclude launch 1", 2)
        self.index.return_value = 8
        self.call("run direct firefox")
        self.assertEqual(launch.call_count, 2)
        self.assertEqual(launch.call_args_list[0], launch.call_args_list[1])
        launch.assert_called_with(NAME, 1000, "firefox", direct.Desktop(()))

    def test_installed_launch_scrubs_arguments_but_leaves_stdin_for_cleanup(self):
        name = "vpd000" + "a" * 9
        launch_file = self.root / (name + ".launch")
        config.write_json(self.root / (name + ".app.json"), {"target": "lab.desktop"})
        with (
            patch.object(config, "owner_uid", return_value=1000),
            patch.object(namespace, "namespace_exists", return_value=True),
            patch.object(direct.probes, "verify_direct"),
            patch.object(direct, "run", side_effect=VpnError("launch stopped")),
            self.assertRaisesRegex(VpnError, "launch stopped"),
        ):
            direct.launch(
                name,
                1000,
                "lab.desktop",
                direct.Desktop(()),
                command=["/usr/bin/true", "private argument"],
            )
        self.assertEqual(launch_file.read_bytes(), b"")
        with patch.object(systemd, "service_state", return_value="inactive"):
            direct.stop(name, installed=True)
        self.assertFalse(launch_file.exists())

    def test_admin_rejects_desktop_command_before_network_changes(self):
        self.configure()
        target = "lab-example.desktop"
        exclusions._save(exclusions.Rules().change("add", kind="app", target=target))
        entry = desktop_apps.Entry(
            target,
            Path("/usr/share/applications") / target,
            "",
            {
                "Exec": "/usr/bin/true --fixed %U",
            },
        )
        with (
            patch.object(desktop_apps, "system_entry", return_value=entry),
            patch.object(direct, "prepare_app", side_effect=VpnError("network reached")) as prepare,
            patch.object(direct, "clear_stale_forwarding") as forwarding,
        ):
            for command in (
                ["/usr/bin/false", "--fixed", "https://example.test/"],
                ["/usr/bin/true", "--changed", "https://example.test/"],
                ["/usr/bin/true", "--fixed", "--extra"],
            ):
                with self.subTest(command=command):
                    data = json.dumps({"command": command, "session": {}, "environment": {}})
                    report, code = self.admin(["exclude", "open", target], data.encode())
                    self.assertEqual(code, 2, report)
            prepare.assert_not_called()
            forwarding.assert_not_called()
        self.firewall.assert_not_called()

    def test_installed_app_rollback_preserves_neighbor(self):
        self.configure()
        configured = exclusions.Rules().change("add", kind="app", target="lab-first.desktop")
        configured = configured.change("add", kind="app", target="lab-second.desktop")
        exclusions._save(configured)
        first, second = "vpd000" + "a" * 9, "vpd001" + "b" * 9
        config.write_json(self.root / (first + ".app.json"), {"target": "lab-first.desktop"})
        entry = desktop_apps.Entry(
            "lab-second.desktop", Path("/usr/share") / "lab.desktop", "", {"Exec": "/usr/bin/true"}
        )
        with (
            patch.object(desktop_apps, "system_entry", return_value=entry),
            patch.object(desktop_apps, "trusted_path", side_effect=lambda path: path),
            patch.object(
                direct,
                "prepare_app",
                return_value=(
                    second,
                    1000,
                    "192.168.1.1",
                    "eth0",
                    direct.Desktop(()),
                ),
            ),
            patch.object(direct, "allow_forwarding"),
            patch.object(namespace, "create_direct"),
            patch.object(namespace, "remove_namespace") as remove,
            patch.object(systemd, "service_state", return_value="inactive"),
            patch.object(direct, "launch", side_effect=VpnError("start failed")),
        ):
            options = cli.parse_arguments(["exclude", "open", "lab-second.desktop"])
            request = {"command": ["/usr/bin/true"], "session": {}, "environment": {}}
            with self.assertRaisesRegex(VpnError, "start failed"):
                exclusions.execute(options, self.store, request)
        remove.assert_called_once_with(second)
        self.assertEqual(main_vpn.current().guard.apps, (first,))
        self.assertEqual(self.firewall.call_args.args[0].apps, (first,))
        self.assertEqual(exclusions.load(), configured)

    @patch.object(namespace, "remove_namespace")
    @patch.object(namespace, "create_direct")
    @patch.object(
        direct, "prepare", return_value=(NAME, 1000, "192.168.1.1", "eth0", direct.Desktop(()))
    )
    @patch.object(direct, "launch", side_effect=VpnError("start failed"))
    @patch.object(systemd, "service_state", return_value="inactive")
    def test_launch_failure_rolls_back(self, service, launch, prepare, create, remove):
        self.configure()
        self.call("run direct firefox", 1)
        self.assertIsNone(main_vpn.current().guard.app)
        self.assertIsNone(self.firewall.call_args.args[0].app)
        remove.assert_called_once_with(NAME)


class ForwardingTests(unittest.TestCase):
    def setUp(self):
        self.docker = [
            "-P FORWARD DROP",
            "-A FORWARD -j DOCKER-USER",
            "-A FORWARD -j DOCKER-FORWARD",
            "-A FORWARD -j ts-forward",
        ]
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.journal = self.root / "direct-forward.json"
        self.enterContext(patch.object(config, "STATE_DIR", self.root))
        self.enterContext(patch.object(direct, "interface", return_value=NAME))
        self.enterContext(patch.object(namespace, "namespace_exists", return_value=True))
        self.chain = self.enterContext(
            patch.object(direct, "_forward_chain", return_value=self.docker)
        )
        self.iptables = self.enterContext(patch.object(direct, "_iptables"))
        self.batch = self.enterContext(patch.object(direct, "run"))
        self.iptables.return_value = SimpleNamespace(stdout=b"-N DOCKER-USER\n", returncode=0)

    def test_append_exact_pair_with_durable_ownership(self):
        self.chain.side_effect = [self.docker, [*self.docker, "out", "reply"]]

        def apply(args, *, data):
            self.assertEqual(config.read_json(self.journal), {"name": NAME, "uplink": "ens34"})
            self.assertEqual(args, ["iptables-nft-restore", "--wait", "3", "--noflush"])
            rows = data.decode().splitlines()
            self.assertEqual(rows[0], "*filter")
            self.assertEqual(rows[-1], "COMMIT")
            self.assertIn(f"-A FORWARD -i {NAME} -o ens34 -s {direct.PEER}/32 ", rows[1])
            self.assertIn(f"-A FORWARD -i ens34 -o {NAME} -d {direct.PEER}/32 ", rows[2])
            self.assertIn("--ctstate ESTABLISHED,RELATED --ctdir REPLY", rows[2])
            self.assertIn(f"--comment vpn-manager-direct-{NAME}", rows[1])
            self.assertNotIn("vpd+", data.decode())

        self.batch.side_effect = apply
        direct.allow_forwarding(NAME, "ens34")
        self.batch.assert_called_once()

    def test_foreign_forwarding_policy_is_untouched(self):
        self.chain.return_value = [*self.docker, "-A FORWARD -j ufw-user-forward"]
        direct.allow_forwarding(NAME, "ens34")
        self.chain.return_value = self.docker
        self.iptables.return_value.stdout += b"-A DOCKER-USER -j DROP\n"
        direct.allow_forwarding(NAME, "ens34")
        self.batch.assert_not_called()
        self.assertFalse(self.journal.exists())

    def test_recover_durable_record_after_runtime_loss_and_retry(self):
        config.write_json(self.journal, {"name": NAME, "uplink": "ens34"})
        self.batch.side_effect = VpnError("external update")
        with self.assertRaises(VpnError):
            direct.remove_forwarding()
        self.assertTrue(self.journal.exists())
        self.batch.side_effect = None
        direct.remove_forwarding()
        data = self.batch.call_args.kwargs["data"].decode()
        self.assertEqual(data.count("-D FORWARD"), 2)
        self.assertEqual(data.count(f"--comment vpn-manager-direct-{NAME}"), 2)
        self.assertNotIn("-A FORWARD", data)
        self.assertFalse(self.journal.exists())

    def test_reject_journal_for_different_session(self):
        config.write_json(self.journal, {"name": NAME, "uplink": "ens34"})
        with self.assertRaises(VpnError):
            direct.remove_forwarding("vpd" + "b" * 12)
        self.assertTrue(self.journal.exists())
        self.batch.assert_not_called()


class NetworkTests(unittest.TestCase):
    @patch.object(main_guard, "_local_policy")
    @patch.object(main_network, "rows")
    @patch.object(main_guard, "run")
    def test_only_local_and_dedicated_interface_get_routes(self, run, rows, local):
        old = main_guard.Guard(("eth0",), (), False, False)
        new = replace(old, app=NAME, destinations=("192.168.1.0/24",))
        rule = {"priority": 32759, "protocol": "kernel", "table": "main", "src": "all"}
        rows.side_effect = [
            [],
            [
                dict(rule, iif="lo", dst="192.168.1.0", dstlen=24),
                dict(rule, iif=NAME),
                dict(rule, iif="eth0", dst=direct.PEER, table=main_guard.LAN_TABLE),
            ],
        ]
        main_guard.direct_routes(old, new)
        self.assertEqual([args.args[0][7] for args in run.call_args_list], ["eth0", "lo", NAME])
        local.assert_called_once_with(old, new)
        rows.side_effect = [[dict(rule, iif="docker0")]]
        with self.assertRaises(VpnError):
            main_guard.direct_routes(new, old)
        self.assertEqual(run.call_count, 3)
        rows.side_effect = [[dict(rule, iif=NAME, protocol="242")], []]
        main_guard.direct_routes(new, old)
        self.assertEqual(run.call_args.args[0][-2:], ["protocol", "242"])

    def test_direct_does_not_claim_lan_ssh_or_bypass_dns_block(self):
        lan = "192.168.1.0/24"
        guard = main_guard.Guard(
            ("eth0",), (("eth0", lan),), False, False, ("192.168.0.0/16",), None, True
        )
        for index in (None, 8):
            output = main_guard._rules(guard, index)["host_output"]
            for rule in output:
                if "ct state established" in rule or "ct direction original" in rule:
                    self.assertIn("ip daddr != " + lan, rule)
            local = output.index(f'oifname "eth0" ip daddr {lan} accept')
            self.assertIn("udp dport", " ".join(output[:local]))

    def test_guard_with_and_without_tunnel(self):
        guard = main_guard.Guard(("eth0",), (), True, False, (IP + "/32",), NAME, True)
        for index in (None, 8):
            rules = main_guard._rules(guard, index)
            forward = " ".join(rules["bridge_forward"])
            output = " ".join(rules["host_output"])
            self.assertNotIn(IP, forward)
            self.assertNotIn("skuid 1000", output)
            self.assertIn(NAME, forward)
            self.assertIn("0x20000000", output)
            self.assertIn("udp dport", output[: output.index("ct direction original")])
            self.assertIn(
                "0x20000000 drop",
                " ".join(main_guard._rules(replace(guard, destinations=()), index)["host_output"]),
            )
            self.assertIn("tailscale0", output)

    @patch.object(config, "owner_uid", return_value=1000)
    @patch.object(namespace, "namespace_exists", return_value=True)
    @patch.object(systemd, "service_state", return_value="active")
    @patch.object(direct.probes, "verify_direct")
    @patch.object(direct, "run")
    def test_chrome_isolated_profile(self, run, verify, service, exists, owner):
        direct.application("chrome")
        direct.launch(NAME, 1000, "chrome", direct.Desktop(()))
        verify.assert_called_once()
        self.assertIn("--property=RestrictNamespaces=~net", verify.call_args.args[0])
        args = run.call_args.args[0]
        self.assertIn("--uid=1000", args)
        self.assertIn("--property=NoNewPrivileges=yes", args)
        self.assertIn("--property=SystemCallFilter=~setns:EPERM", args)
        self.assertNotIn("--property=RestrictNamespaces=~net", args)
        self.assertIn("--property=NetworkNamespacePath=/run/netns/" + NAME, args)
        self.assertIn("--property=RuntimeDirectory=" + NAME, args)
        self.assertEqual(
            args[args.index("--") + 1 :],
            [
                "/opt/google/chrome/chrome",
                "--user-data-dir=/run/" + NAME,
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )
        with self.assertRaises(InputError):
            direct.application("chrome --no-sandbox")

    @patch.object(config, "owner_uid", return_value=1000)
    @patch.object(namespace, "namespace_exists", return_value=True)
    @patch.object(systemd, "service_state", return_value="active")
    @patch.object(direct, "run")
    def test_no_launch_without_dns_and_https(self, run, service, exists, owner):
        with patch("vpn_manager.linux.probes._read") as read:
            for outputs in ([None], [b"93.184.215.14 STREAM api.ipify.org", None]):
                read.side_effect = outputs
                with self.assertRaisesRegex(VpnError, "DNS|HTTPS"):
                    direct.launch(NAME, 1000, "firefox", direct.Desktop(()))
                run.assert_not_called()

    @patch.object(config, "owner_uid", return_value=1000)
    @patch.object(namespace, "namespace_exists", return_value=True)
    @patch.object(systemd, "service_state", return_value="active")
    @patch.object(direct, "run")
    def test_no_root_or_host_resolver(self, run, service, exists, owner):
        with self.assertRaises(VpnError):
            direct.launch(NAME, 0, "firefox", direct.Desktop(()))
        with self.assertRaises(InputError):
            direct.launch(NAME, 1000, "sh", direct.Desktop(()))
        run.assert_not_called()
        with patch(
            "vpn_manager.linux.probes._read",
            side_effect=[b"93.184.215.14 STREAM api.ipify.org", b"9.9.9.9"],
        ) as read:
            direct.launch(NAME, 1000, "firefox", direct.Desktop(()))
            for call in read.call_args_list:
                self.assertIn("--uid=1000", call.args[0])
                self.assertIn("--property=NetworkNamespacePath=/run/netns/" + NAME, call.args[0])
                self.assertIn(":/etc/resolv.conf", " ".join(call.args[0]))
        args = run.call_args.args[0]
        self.assertIn("--uid=1000", args)
        self.assertIn("--no-remote", args)
        self.assertIn("--property=NetworkNamespacePath=/run/netns/" + NAME, args)
        self.assertIn(":/etc/resolv.conf", " ".join(args))
        self.assertIn(":/etc/nsswitch.conf", " ".join(args))

    @patch.object(main_network, "rows", return_value=[{"dst": "default", "dev": "eth0"}])
    @patch.object(direct, "run")
    def test_only_physical_dns(self, run, rows):
        run.return_value.stdout = b"Link 7 (eth0): 127.0.0.53 192.168.1.1"
        self.assertEqual(direct._resolver(("eth0",)), ("eth0", "192.168.1.1"))
        run.assert_called_once_with(["resolvectl", "dns", "eth0"])
        run.return_value.stdout = b"Link 7 (eth0): 127.0.0.53 ::1"
        with self.assertRaises(VpnError):
            direct._resolver(("eth0",))

    def test_direct_tampering_fails_semantic_check(self):
        token = "b" * 32
        guard = main_guard.Guard(("eth0",), (), True, False, (IP + "/32",), NAME, True)
        entries = [{"chain": {"name": "owner_" + token}}]
        dns_entries = [{"chain": {"name": "owner_" + token}}]
        for chain, rules in main_guard._rules(guard, 7).items():
            table_entries = dns_entries if chain == "dns_output" else entries
            kind, hook, priority, policy = main_guard.HOOKS[chain]
            table_entries.append(
                {
                    "chain": {
                        "name": chain,
                        "type": kind,
                        "hook": hook,
                        "prio": priority,
                        "policy": policy,
                    }
                }
            )
            for rule in rules:
                table_entries.append({"rule": {"chain": chain, "expr": [{"match": rule}]}})
        expected = json.loads(json.dumps(entries + dns_entries))
        with (
            patch.object(
                main_guard,
                "_table",
                side_effect={
                    main_guard.TABLE: entries,
                    main_guard.DNS_TABLE: dns_entries,
                }.get,
            ),
            patch.object(main_guard, "_reference", return_value=expected),
        ):
            self.assertTrue(main_guard.protected(guard, token, 7))
            rule = next(entry["rule"] for entry in entries if IP in str(entry))
            rule["expr"][0]["match"] = rule["expr"][0]["match"].replace(IP, "0.0.0.0")
            self.assertFalse(main_guard.protected(guard, token, 7))
