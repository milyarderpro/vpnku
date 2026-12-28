import json
import unittest
from unittest.mock import patch

from test_profiles import wireguard_fixture

from vpn_manager.linux import probes
from vpn_manager.services import health
from vpn_manager.services.profiles import Profile
from vpn_manager.wg_config import parse_wireguard


def report(name: str, address: str | None, *, active: bool = True) -> dict:
    return {
        "profile": name,
        "public_ip": address,
        "desired_up": active,
        "ready": bool(address),
        "reasons": [],
        "tunnel_unit": "active" if active else "inactive",
    }


class HealthTests(unittest.TestCase):
    def test_duplicate_and_unknown_states_do_not_pass_unique_readiness(self):
        reports = [
            report("alpha", "8.8.8.8"),
            report("beta", "8.8.8.8"),
            report("gamma", "1.1.1.1"),
            report("delta", None),
            report("stopped", None, active=False),
        ]
        health.annotate_duplicates(reports, unique=True)
        self.assertEqual(reports[0]["duplicates"], ["beta"])
        self.assertEqual(reports[0]["reasons"], ["duplicate_ip"])
        self.assertEqual(reports[2]["reasons"], ["unique_ip_unverified"])
        self.assertFalse(reports[2]["ready"])
        health.annotate_duplicates([reports[2], reports[4]])
        self.assertEqual(reports[2]["uniqueness"], "verified")

    @patch("vpn_manager.linux.probes._read", return_value=b"8.8.8.8")
    def test_each_ip_probe_uses_a_distinct_explicit_protected_path(self, read):
        self.assertEqual(probes.public_ip(namespace="vpm-alpha", address="1.1.1.1"), "8.8.8.8")
        self.assertEqual(read.call_args.args[0][:4], ["ip", "netns", "exec", "vpm-alpha"])
        self.assertIn("--resolve", read.call_args.args[0])
        self.assertEqual(probes.public_ip(port=18001), "8.8.8.8")
        self.assertIn("--socks5-hostname", read.call_args.args[0])
        self.assertIn("127.0.0.1:18001", read.call_args.args[0])
        self.assertEqual(probes.relay_public_ip("alpha"), "8.8.8.8")
        self.assertIn("localhost/run/vpn-manager-relays/alpha/socks.sock", read.call_args.args[0])
        self.assertNotIn("--ipv4", read.call_args.args[0])
        with self.assertRaises(ValueError):
            probes.public_ip()

    @patch("vpn_manager.linux.probes._read", return_value=b"9.9.9.9")
    def test_explicit_host_probe_uses_https_and_bypasses_proxies(self, read):
        self.assertEqual(probes.host_public_ip(), "9.9.9.9")
        args = read.call_args.args[0]
        self.assertEqual(args[:2], ["curl", "-q"])
        self.assertIn("=https", args)
        self.assertEqual(args[args.index("--noproxy") + 1], "*")
        self.assertEqual(args[-1], "https://api.ipify.org/")
        self.assertNotIn("--socks5-hostname", args)
        for bad in (b"127.0.0.1", b"not an IP", b"2001:db8::1", None):
            with self.subTest(body=bad):
                read.return_value = bad
                self.assertIsNone(probes.host_public_ip())

    @patch("vpn_manager.linux.probes._read")
    def test_guard_rejects_an_extra_accept_rule(self, read):
        device = "vpm-alpha"
        objects = [{"chain": {"policy": "drop", "hook": "output"}}]
        for allowed in ("lo", device):
            objects.append(
                {
                    "rule": {
                        "expr": [
                            {
                                "match": {
                                    "op": "==",
                                    "left": {"meta": {"key": "oifname"}},
                                    "right": allowed,
                                }
                            },
                            {"accept": None},
                        ]
                    }
                }
            )
        read.return_value = json.dumps({"nftables": objects}).encode()
        self.assertTrue(probes.route_guard_present(device))
        objects.append({"rule": {"expr": [{"accept": None}]}})
        read.return_value = json.dumps({"nftables": objects}).encode()
        self.assertFalse(probes.route_guard_present(device))

    @patch("vpn_manager.services.health._collect_ip")
    @patch("vpn_manager.services.health.namespace.namespace_exists", return_value=True)
    @patch("vpn_manager.services.health.probes.route_guard_present", return_value=True)
    @patch("vpn_manager.services.health.socks.socks_responds", return_value=True)
    @patch("vpn_manager.services.health.systemd.service_state", return_value="active")
    @patch("vpn_manager.services.health.connections.inspect")
    def test_tunnel_link_down_is_blocked_even_with_a_live_proxy(
        self,
        inspect,
        _unit,
        _proxy,
        _guard,
        _namespace,
        collect,
    ):
        profile = Profile("alpha", parse_wireguard(wireguard_fixture()), port=18001)
        inspect.return_value = {
            **profile.public(),
            "tunnel_unit": "active",
            "tunnel_link": "down",
            "desired_up": True,
        }
        result = health.measure(profile)
        self.assertTrue(result["proxy_listening"])
        self.assertEqual(result["state"], "blocked")
        self.assertFalse(result["ready"])
        collect.assert_not_called()

    def test_service_check_failure_does_not_report_tunnel_down(self):
        state, reasons = health._diagnosis(
            {
                "tunnel_unit": "active",
                "tunnel_link": "up",
                "route_protected": True,
                "dns_check": "passed",
                "tunnel_public_ip": None,
                "proxy_listening": True,
            },
            require_proxy=True,
        )
        self.assertEqual(state, "unknown")
        self.assertEqual(reasons, ["tunnel_ip_unverified"])

    @patch.object(probes, "_read", return_value=b"api.ipify.org IN A 93.184.215.14\n")
    def test_resolved_record_query_uses_only_supported_flags(self, read):
        self.assertEqual(probes.lookup_main_probe("vpmmain0"), "93.184.215.14")
        command = read.call_args.args[0]
        self.assertIn("--type=A", command)
        self.assertNotIn("--search=no", command)
        self.assertIn("--interface=vpmmain0", command)
        self.assertIn("--protocol=dns", command)
        self.assertIn("--cache=no", command)
