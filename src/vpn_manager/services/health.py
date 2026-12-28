from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from vpn_manager.linux import namespace, probes, socks, systemd
from vpn_manager.services import connections, duplicate_ip, proxy
from vpn_manager.services.profiles import Profile, resource_name


def main_state(status: dict[str, Any]) -> str:
    protection = status["protection"]
    if protection == "default":
        return "inactive"
    if protection == "active":
        if status["connection"] == "down":
            return "blocked"
        if status["connection"] == "verified":
            return "healthy"
    return "unknown"


def _collect_ip(name: str, report: dict[str, Any], *, probe_relay: bool) -> None:
    address = probes.lookup_probe_host(name)
    report["dns_check"] = "passed" if address else "failed"
    if address:
        report["tunnel_public_ip"] = probes.public_ip(namespace=name, address=address)
    if probe_relay and not report["proxy_listening"]:
        report["proxy_public_ip"] = probes.relay_public_ip(report["profile"])
    elif report["proxy_listening"]:
        report["proxy_public_ip"] = probes.public_ip(port=report["proxy_port"])
    if report["proxy_public_ip"]:
        report["proxy_dns_check"] = "passed"
    report["last_handshake"] = probes.last_handshake(name)


def _diagnosis(
    report: dict[str, Any], require_proxy: bool, *, probe_relay: bool = False
) -> tuple[str, list[str]]:
    if report.get("replacement_pending"):
        return "degraded", ["replacement_pending"]
    if report["tunnel_unit"] in {"activating", "reloading"}:
        return "connecting", ["tunnel_connecting"]
    if report["tunnel_unit"] == "failed":
        return "degraded", ["tunnel_service_failed"]
    if report["tunnel_link"] == "down":
        if report["desired_up"] or report["tunnel_unit"] == "active":
            return "blocked", ["tunnel_link_down"]
        return "inactive", ["tunnel_inactive"]
    if not report["route_protected"]:
        return "unknown", ["route_protection_unverified"]
    reasons = []
    if require_proxy and not (
        report["proxy_listening"] or (probe_relay and report["proxy_public_ip"])
    ):
        reasons.append("proxy_unavailable")
    if report["dns_check"] != "passed":
        reasons.append("dns_failed")
    if report["tunnel_public_ip"] is None:
        reasons.append("tunnel_ip_unverified")
    elif require_proxy:
        if report["proxy_public_ip"] is None:
            reasons.append("proxy_ip_unverified")
        elif report["proxy_public_ip"] != report["tunnel_public_ip"]:
            reasons.append("proxy_ip_mismatch")
    if reasons:
        degraded = "proxy_ip_mismatch" in reasons or "proxy_unavailable" in reasons
        return ("degraded" if degraded else "unknown"), reasons
    return "healthy", []


def measure(
    profile: Profile, *, require_proxy: bool | None = None, probe_relay: bool = False
) -> dict[str, Any]:
    name = resource_name(profile.name)
    report = connections.inspect(profile)
    port = profile.port
    proxy_state = systemd.service_state(proxy.proxy_units(profile.name)[0]) if port else None
    protected = namespace.namespace_exists(name) and probes.route_guard_present(name)
    listening = bool(port and proxy_state == "active" and socks.socks_responds(port))
    requested = proxy.requested(profile.name)
    report.update(
        proxy=proxy.url(profile),
        proxy_unit=proxy_state,
        proxy_listening=listening,
        proxy_requested=requested,
        dns_check="unknown",
        proxy_dns_check="unknown",
        tunnel_public_ip=None,
        proxy_public_ip=None,
        public_ip=None,
        last_handshake=None,
        verified_at=None,
        route_protected=protected,
        duplicates=[],
        uniqueness="unchecked",
    )
    if protected and report["tunnel_link"] == "up":
        _collect_ip(name, report, probe_relay=requested)
    if require_proxy is None:
        require_proxy = port is not None
    gated = requested and duplicate_ip.enabled(profile.name) and not proxy.permitted(profile.name)
    state, reasons = _diagnosis(report, require_proxy, probe_relay=probe_relay or gated)
    if state == "healthy":
        report["public_ip"] = report["tunnel_public_ip"]
        report["verified_at"] = datetime.now(UTC).isoformat()
    report.update(
        state=state,
        reasons=reasons,
        ready=not reasons,
        is_connected=bool(report["tunnel_public_ip"]),
        checked_at=datetime.now(UTC).isoformat(),
    )
    if not probe_relay:
        _report_duplicate_gate(profile.name, report)
    return report


def _report_duplicate_gate(name: str, report: dict[str, Any]) -> None:
    setting = duplicate_ip.report(name, active=_counts_for_uniqueness(report))
    report["auto_resolve_duplicate_ip"] = setting
    if not setting["enabled"] or setting["status"] == "offline":
        return
    if report["tunnel_link"] == "down":
        if report["state"] in {"blocked", "degraded"}:
            setting.update(status="blocked", reason=report["reasons"][0])
        return
    requested = proxy.requested(name)
    gated = requested and not proxy.permitted(name)
    if gated or setting["status"] != "online":
        phase = setting["status"] if setting["status"] != "online" else "checking"
        setting["status"] = phase
        report.update(
            state=phase, ready=False, reasons=[setting["reason"] or "unique_ip_unverified"]
        )
    elif requested and not report["proxy_listening"]:
        setting.update(status="blocked", reason="proxy_unavailable")
        report.update(state="blocked", ready=False, reasons=["proxy_unavailable"])


def inspect_host(*, check_ip: bool = False) -> dict[str, Any]:
    """Report the configured mode and, when requested, the observed public IPv4."""
    address = probes.host_public_ip() if check_ip else None
    state = "verified" if address else ("failed" if check_ip else "not_checked")
    return {
        "host_network": "jaringan bawaan",
        "host_network_status": "unverified",
        "host_ip_check": {
            "state": state,
            "public_ip": address,
            "checked_at": datetime.now(UTC).isoformat() if check_ip else None,
        },
    }


def _counts_for_uniqueness(report: dict[str, Any]) -> bool:
    return bool(
        report["desired_up"]
        or report["tunnel_unit"] in {"active", "activating", "reloading", "deactivating"}
        or report.get("tunnel_link") == "up"
    )


def summarize_duplicate_check(reports: list[dict[str, Any]]) -> tuple[dict[str, Any], bool]:
    """Return a report and whether the duplicate check found an actionable problem."""
    active = [report for report in reports if _counts_for_uniqueness(report)]
    duplicates = [report["profile"] for report in active if report["duplicates"]]
    unverified = [report["profile"] for report in active if report["public_ip"] is None]
    if not active:
        state = "no_active_profiles"
    elif duplicates:
        state = "duplicate"
    elif unverified:
        state = "unverified"
    else:
        state = "verified"
    return {
        "state": state,
        "active_profiles": [report["profile"] for report in active],
        "duplicate_profiles": duplicates,
        "unverified_profiles": unverified,
    }, bool(duplicates or unverified)


def annotate_duplicates(reports: list[dict[str, Any]], *, unique: bool = False) -> None:
    active = [report for report in reports if _counts_for_uniqueness(report)]
    unknown = any(report["public_ip"] is None for report in active)
    for report in reports:
        if not _counts_for_uniqueness(report):
            report.update(duplicates=[], uniqueness="not_applicable")
            continue
        address = report["public_ip"]
        report["duplicates"] = [
            peer["profile"]
            for peer in active
            if address is not None
            and peer["profile"] != report["profile"]
            and peer["public_ip"] == address
        ]
        if report["duplicates"]:
            report["uniqueness"] = "duplicate"
            reason = "duplicate_ip"
        elif address is None or unknown:
            report["uniqueness"] = "unknown"
            reason = "unique_ip_unverified"
        else:
            report["uniqueness"] = "verified"
            reason = None
        if unique and reason:
            report["reasons"].append(reason)
            report["ready"] = False


def measure_all(
    profiles: list[Profile], *, unique: bool = False, probe_relay: bool = False
) -> list[dict[str, Any]]:
    def inspect(profile: Profile) -> dict[str, Any]:
        if probe_relay:
            return measure(profile, require_proxy=proxy.requested(profile.name), probe_relay=True)
        return measure(profile)

    with ThreadPoolExecutor(max_workers=4) as pool:
        reports = list(pool.map(inspect, profiles))
    annotate_duplicates(reports, unique=unique)
    return reports
