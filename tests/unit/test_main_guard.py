import json
import tempfile
import unittest
from configparser import ConfigParser
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from vpn_manager.errors import VpnError
from vpn_manager.linux import main_guard, systemd
from vpn_manager.services import main_vpn


class BootTests(unittest.TestCase):
    def test_boot_failure_blocks_network_managers_without_isolating_desktop(self):
        unit = ConfigParser()
        unit.read(Path(__file__).resolve().parents[2] / "systemd" / systemd.RECOVERY_BOOT_UNIT)
        self.assertIn("nftables.service", unit["Unit"]["After"].split())
        self.assertNotIn("OnFailure", unit["Unit"])
        self.assertNotIn("OnFailureJobMode", unit["Unit"])
        self.assertEqual(unit["Install"]["WantedBy"], "multi-user.target")
        for target in ("network-pre.target", "NetworkManager.service", "systemd-networkd.service"):
            self.assertIn(target, unit["Unit"]["Before"].split())
            self.assertIn(target, unit["Install"]["RequiredBy"].split())

    @patch.object(systemd, "run")
    def test_old_boot_dependencies_refuse_activation(self, run):
        run.return_value.stdout = systemd.RECOVERY_BOOT_UNIT.encode()
        run.return_value.returncode = 0
        units = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(systemd, "UNIT_DIR", units))
        service = units / systemd.RECOVERY_BOOT_UNIT
        service.touch()
        for manager in ("NetworkManager.service", "systemd-networkd.service"):
            with self.assertRaises(VpnError):
                systemd.require_main_boot_guard()
            directory = units / f"{manager}.requires"
            directory.mkdir()
            (directory / service.name).symlink_to(service)
        systemd.require_main_boot_guard()
        run.return_value.returncode = 1
        with self.assertRaisesRegex(VpnError, "boot guard must be enabled"):
            systemd.require_main_boot_guard()


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.guard = main_guard.Guard(("eth0", "eth1"), (), True, False)
        self.token = "a" * 32
        self.tables = {
            name: [
                {"table": {"family": "inet", "name": name}},
                {"chain": {"family": "inet", "table": name, "name": "owner_" + self.token}},
            ]
            for name in (main_guard.TABLE, main_guard.DNS_TABLE)
        }
        self.rules = {}
        for name, lines in main_guard._rules(self.guard, 7).items():
            table = main_guard.DNS_TABLE if name == "dns_output" else main_guard.TABLE
            base = {"family": "inet", "table": table}
            kind, hook, priority, policy = main_guard.HOOKS[name]
            self.tables[table].append(
                {
                    "chain": {
                        **base,
                        "name": name,
                        "type": kind,
                        "hook": hook,
                        "prio": priority,
                        "policy": policy,
                    }
                }
            )
            rules = [{**base, "chain": name, "expr": [{"accept": None}]} for _ in lines]
            self.rules[name] = rules
            self.tables[table].extend({"rule": rule} for rule in rules)
        self.entries = [entry for table in self.tables.values() for entry in table]
        self.output = self.rules["host_output"]
        self.output[3]["expr"] = [
            {
                "match": {
                    "op": "==",
                    "left": {"payload": {"protocol": "udp", "field": "dport"}},
                    "right": {"set": [53, 853, 5353, 5355]},
                }
            },
            {"drop": None},
        ]
        self.rules["bridge_post"][0]["expr"] = [{"masquerade": None}]
        data = json.dumps({"nftables": self.entries}).encode()
        self.run = self.enterContext(
            patch.object(
                main_guard,
                "run",
                return_value=CompletedProcess([], 0, data, b""),
            )
        )
        self.enterContext(patch.object(main_guard, "_table", side_effect=self.tables.get))

    def protected(self):
        return main_guard.protected(self.guard, self.token, 7)

    @patch.object(main_guard, "_delete_devices")
    @patch.object(main_guard, "_owned_tables", return_value=[])
    @patch.object(main_guard, "_policy")
    @patch.object(main_guard, "_local_policy")
    @patch.object(main_guard, "_discard_device")
    @patch.object(main_guard, "_boot_gateways")
    def test_release_removes_owned_policy_when_firewall_is_absent(
        self,
        gateways,
        discard,
        local,
        policy,
        _owned_tables,
        delete,
    ):
        self.run.reset_mock()
        main_guard.release(self.guard, self.token)
        policy.assert_called_once_with(remove=True)
        delete.assert_called_once_with(self.token)
        local.assert_called_once_with(self.guard, self.guard, remove=True)
        discard.assert_called_once_with(self.token, remove=True)
        gateways.assert_called_once_with(self.guard, remove=True)
        self.run.assert_not_called()

    @patch.object(main_guard.main_network, "rows")
    def test_release_policy_keeps_foreign_rules(self, rows):
        rows.return_value = [
            {"priority": 32761, "src": "all", "table": "main"},
            {"priority": 32762, "src": "all", "action": "unreachable", "protocol": "kernel"},
            {"priority": 32766, "src": "all", "table": "main", "protocol": "kernel"},
        ]
        main_guard._policy(remove=True)
        self.assertEqual(
            [call.args[0] for call in rows.call_args_list],
            [["ip", "-j", "-d", family, "rule", "show"] for family in ("-4", "-6")],
        )
        self.assertEqual(
            [call.args[0] for call in self.run.call_args_list],
            [
                ["ip", family, "rule", "del", "pref", "32762", "unreachable", "protocol", "kernel"]
                for family in ("-4", "-6")
            ],
        )

    @patch.object(main_guard.main_network, "rows", return_value=[])
    def test_boot_policy_uses_protocol_preserved_by_networkd(self, _rows):
        main_guard._policy()
        self.assertEqual(self.run.call_count, 38)
        self.assertTrue(
            all(call.args[0][-2:] == ["protocol", "kernel"] for call in self.run.call_args_list)
        )

    @patch.object(main_guard.main_network, "rows", return_value=[])
    def test_boot_gateway_lookup_is_bound_and_has_no_broader_fallback(self, rows):
        guard = main_guard.Guard(
            ("eth0",),
            (("eth0", "10.0.2.0/24"), ("docker0", "172.17.0.0/16")),
            False,
            False,
        )
        main_guard._boot_gateways(guard)
        self.run.assert_called_once_with(
            [
                "ip",
                "-4",
                "rule",
                "add",
                "pref",
                "32758",
                "iif",
                "lo",
                "oif",
                "eth0",
                "to",
                "10.0.2.0/24",
                "lookup",
                "main",
                "suppress_prefixlength",
                "23",
                "protocol",
                "kernel",
            ]
        )
        self.run.reset_mock()
        rows.side_effect = [
            [
                {
                    "priority": 32758,
                    "src": "all",
                    "iif": "lo",
                    "oif": "eth0",
                    "dst": "10.0.2.0",
                    "dstlen": 24,
                    "table": "main",
                    "suppress_prefixlen": 23,
                    "protocol": "kernel",
                }
            ],
            [],
        ]
        main_guard._boot_gateways(guard, remove=True)
        self.assertEqual(self.run.call_args.args[0][3], "del")

    def test_dns_selector_handles_iproute_output_without_protocol_database(self):
        rule = next(rule for rule in main_guard.ROUTE_RULES if rule[1] == "5111")
        row = {
            "priority": 5111,
            "src": "all",
            "iif": "lo",
            "table": main_guard.ROUTE_TABLE,
            "protocol": "kernel",
            "dport": 53,
        }
        for protocol in ("ipproto-17", "17", "udp"):
            self.assertTrue(main_guard._owned_rule(dict(row, ipproto=protocol), rule))
        self.assertFalse(main_guard._owned_rule(dict(row, ipproto="ipproto-6"), rule))

    def test_dns_failure_rules_match_local_dns_before_lan_and_direct(self):
        rows = []
        stops = []
        for lookup in (rule for rule in main_guard.ROUTE_RULES if 5111 <= int(rule[1]) <= 5117):
            (stop,) = (
                rule
                for rule in main_guard.ROUTE_RULES
                if rule[2:8] == lookup[2:8] and rule[-1] == "unreachable"
            )
            self.assertLess(int(lookup[1]), int(stop[1]))
            self.assertLess(int(stop[1]), 32756)
            row = {
                "priority": int(stop[1]),
                "src": "all",
                "iif": "lo",
                "protocol": "kernel",
                "ipproto": lookup[5],
                "dport": int(lookup[7]),
                "action": "unreachable",
            }
            self.assertTrue(main_guard._owned_rule(row, stop))
            self.assertFalse(main_guard._owned_rule(dict(row, iif="vpd-lab"), stop))
            self.assertFalse(main_guard._owned_rule(dict(row, action="blackhole"), stop))
            rows.append(row)
            stops.append(stop)

        self.assertEqual(len(stops), 7)
        self.run.reset_mock()
        with patch.object(main_guard.main_network, "rows", return_value=rows):
            main_guard._policy(remove=True)
        self.assertEqual(
            [call.args[0] for call in self.run.call_args_list],
            [
                ["ip", family, "rule", "del", *stop, "protocol", "kernel"]
                for family in ("-4", "-6")
                for stop in stops
            ],
        )

    @patch.object(main_guard.main_network, "rows")
    def test_legacy_unrestricted_rule_is_removed_without_reinstalling_it(self, rows):
        rows.return_value = [
            {
                "priority": 32760,
                "src": "all",
                "table": "main",
                "protocol": "kernel",
                "suppress_prefixlen": 0,
            },
        ]
        main_guard._policy()
        changes = [call.args[0] for call in self.run.call_args_list if "32760" in call.args[0]]
        self.assertEqual(len(changes), 2)
        self.assertTrue(all(command[3] == "del" for command in changes))

    @patch.object(main_guard, "_route_rows", return_value=[])
    @patch.object(
        main_guard.main_network, "host_links", return_value={"eth0": "ether", "br0": "bridge"}
    )
    def test_copies_only_saved_lan_and_pins_bridge_return_routes(self, _links, _routes):
        guard = main_guard.Guard(
            ("eth0",),
            (("eth0", "10.0.0.0/24"), ("br0", "172.17.0.0/16")),
            False,
            False,
        )
        main_guard._local_policy(guard, guard)
        self.assertEqual(
            [
                (call.args[0][4], call.args[0][6], call.args[0][10])
                for call in self.run.call_args_list
            ],
            [
                ("10.0.0.0/24", "eth0", main_guard.LAN_TABLE),
                ("172.17.0.0/16", "br0", main_guard.LAN_TABLE),
                ("172.17.0.0/16", "br0", main_guard.BRIDGE_TABLE),
            ],
        )

    def test_equal_count_does_not_hide_rule_changes(self):
        for chain, pos in (
            ("host_output", 3),
            ("host_input", 1),
            ("bridge_forward", 0),
            ("bridge_post", 0),
            ("dns_output", 3),
        ):
            with self.subTest(chain=chain):
                rule = self.rules[chain][pos]
                original = rule["expr"]
                rule["expr"] = [{"return": None}]
                self.assertFalse(self.protected())
                rule["expr"] = original

    def test_rule_order_matters(self):
        left, right = self.output[2:4]
        left["expr"], right["expr"] = right["expr"], left["expr"]
        self.assertFalse(self.protected())

    def test_membership_and_verdict_matter(self):
        dns = self.output[3]["expr"]
        dns[0]["match"]["right"]["set"].remove(53)
        self.assertFalse(self.protected())
        dns[0]["match"]["right"]["set"].append(53)
        dns[-1] = {"accept": None}
        self.assertFalse(self.protected())

    def test_metadata_and_set_order_do_not_matter(self):
        self.output[3]["handle"] = 516
        dns = self.output[3]["expr"]
        dns[0]["match"]["right"]["set"].reverse()
        dns.insert(1, {"counter": {"packets": 22, "bytes": 903}})
        self.assertTrue(self.protected())
        args = self.run.call_args
        self.assertEqual(args.args[0][:2], ["unshare", "--net"])
        self.assertIn(b"oif 7 accept", args.kwargs["data"])
        self.assertNotIn(b"delete table", args.kwargs["data"])

    def test_dormant_or_unreadable_table_is_not_protection(self):
        self.entries[0]["table"]["flags"] = ["dormant"]
        self.assertFalse(self.protected())
        del self.entries[0]["table"]["flags"]
        self.run.return_value.stdout = b"invalid"
        self.assertFalse(self.protected())
        self.run.side_effect = VpnError("No namespace")
        self.assertFalse(self.protected())

    def test_missing_either_table_is_not_protection(self):
        for name in (main_guard.TABLE, main_guard.DNS_TABLE):
            with self.subTest(name=name), patch.dict(self.tables, {name: None}):
                self.assertFalse(self.protected())

    def test_changed_guard_prevents_verified_connection(self):
        self.output[3]["expr"] = [{"accept": None}]
        state = main_vpn.MainVPN("primary", self.token, "192.0.2.1:51820", self.guard)
        with (
            patch.object(main_guard, "index", return_value=7),
            patch.object(main_vpn, "probes") as probes,
        ):
            report = main_vpn._health(state, check_ip=True)
        self.assertEqual(report["protection"], "unverified")
        self.assertEqual(report["connection"], "unverified")
        probes.lookup_main_probe.assert_not_called()

    @patch.object(main_guard.socket, "if_nametoindex", return_value=7)
    def test_live_binding_must_resolve_to_expected_index(self, lookup):
        for key in ("iif", "oif"):
            with self.subTest(key=key):
                match = {"op": "==", "left": {"meta": {"key": key}}, "right": "7"}
                self.output[2]["expr"] = [{"match": match}, {"accept": None}]
                self.run.return_value.stdout = json.dumps({"nftables": self.entries}).encode()
                match["right"] = main_guard.DEVICE
                lookup.return_value = 7
                self.assertTrue(self.protected())
                lookup.return_value = 8
                self.assertFalse(self.protected())
                lookup.return_value = 7
                match["right"] = "eth0"
                self.assertFalse(self.protected())
                match["right"] = main_guard.DEVICE
                match["left"]["meta"]["key"] = key + "name"
                self.assertFalse(self.protected())
