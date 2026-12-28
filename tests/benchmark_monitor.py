"""Run with PYTHONPATH=src:tests/unit python tests/benchmark_monitor.py."""

from contextlib import contextmanager
from statistics import median
from threading import Lock
from time import perf_counter, sleep
from types import SimpleNamespace
from unittest.mock import patch

from test_duplicate_ip import DuplicateIPTests

from vpn_manager import admin, config
from vpn_manager.errors import BusyError, ReconnectIssue
from vpn_manager.services import automatic, health


def run(lab, size, case):
    name = "vpn02"
    for i in range(1, size + 1):
        address = 1 if i == 2 and case == "conflict" else i
        lab.profile(f"vpn{i:02}", i, i, f"192.0.2.{address}")
    if case == "schedule":
        automatic.configure_schedule(name, "1m")
        lab.clock.return_value += 61
    if case == "recovery":
        automatic._save(name, automatic.Retry("profile", attempts=1, due=99))
        lab.observe.return_value = automatic.Observation(ReconnectIssue.LINK)

    holds, waits, status, info = [], [], [], []
    lock = config.change_lock
    measure_all = health.measure_all
    probes = busy = requests = 0
    counter = Lock()
    reading_status = False

    @contextmanager
    def timed(path, **kwargs):
        start = perf_counter()
        with lock(path, **kwargs):
            acquired = perf_counter()
            if reading_status and path == config.LOCK_FILE:
                waits.append(acquired - start)
            yield
            if path == config.LOCK_FILE and not kwargs.get("shared"):
                holds.append(perf_counter() - acquired)

    def read():
        nonlocal requests, busy, reading_status
        requests += 1
        start = perf_counter()
        reading_status = True
        try:
            report, code = admin._profile_action("status", SimpleNamespace(host_ip=False))
        except BusyError:
            busy += 1
            return
        finally:
            reading_status = False
        lab.assertEqual((len(report["profiles"]), code), (size, 0))
        status.append(perf_counter() - start)
        start = perf_counter()
        row, code = admin._profile_action(
            "info", SimpleNamespace(profile="vpn01", menu_role="profile")
        )
        lab.assertEqual((row["profile"], code), ("vpn01", 0))
        info.append(perf_counter() - start)

    def measure(profile, *, probe_relay=False, **kwargs):
        nonlocal probes
        sleep(0.020 if probe_relay else 0.005)
        if probe_relay:
            with counter:
                probes += 1
        return lab.probe(profile, require_proxy=True, probe_relay=True)

    def audit(profiles, **kwargs):
        if kwargs.get("probe_relay"):
            read()
        return measure_all(profiles, **kwargs)

    def verify(*args):
        read()
        sleep(0.020)
        return lab.addresses[name], None

    with (
        patch.object(config, "change_lock", timed),
        patch.object(config, "profile_confirmation_key", return_value=b"x" * 32),
        patch.object(admin, "ProfileStore", return_value=lab.store),
        patch.object(health, "inspect_host", return_value={"host_ip_check": {}}),
        patch.object(health, "measure", side_effect=measure),
        patch.object(health, "measure_all", side_effect=audit),
        patch.object(automatic, "_verify_profile_ip", side_effect=verify) as single,
    ):
        automatic.tick(name)
        lab.assertEqual(probes, size * (4 if case == "conflict" else 1))
        lab.assertEqual(single.call_count, {"schedule": 2, "recovery": 1}.get(case, 0))
        lab.assertEqual(lab.restart.call_count, {"conflict": 3, "audit": 0}.get(case, 1))
        if not status:
            read()  # Uncontended reference only, excluded from the busy ratio.
            requests -= 1
    print(
        size,
        case,
        f"{max(holds) * 1000:.1f}",
        f"{busy}/{requests}",
        probes,
        single.call_count,
        lab.restart.call_count,
        *(f"{median(xs) * 1000:.3f}" for xs in (waits, status, info)),
    )


if __name__ == "__main__":
    print("profiles case max_write_ms busy audit single restart wait_ms status_ms info_ms")
    for size in (10, 25, 50):
        for case in ("audit", "conflict", "schedule", "recovery"):
            lab = DuplicateIPTests()
            try:
                lab.setUp()
                run(lab, size, case)
            finally:
                lab.doCleanups()
