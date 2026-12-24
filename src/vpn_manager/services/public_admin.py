"""Authorize physical replies for existing SSH and XRDP listeners."""

from argparse import Namespace
from dataclasses import asdict, replace
from ipaddress import IPv4Address, IPv4Network
from typing import TYPE_CHECKING, Any

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.linux import main_guard, main_network
from vpn_manager.linux.main_guard import PublicAdmin
from vpn_manager.services import recovery

if TYPE_CHECKING:
    from vpn_manager.services.main_vpn import MainVPN

WARNING = "Keep Tailscale or the provider console open and test a new public login."


def _rules(grants: tuple[PublicAdmin, ...]) -> list[dict[str, Any]]:
    return [asdict(grant) for grant in grants]


def _grant(options: Namespace) -> PublicAdmin:
    try:
        sources = tuple(sorted({str(IPv4Network(value)) for value in options.source}))
        return PublicAdmin(options.service, options.interface, str(IPv4Address(options.local)),
                           options.port, sources)
    except ValueError:
        raise InputError("Use a private local IPv4, a TCP port and approved remote IPv4 sources.") from None


def check_direct(grants: tuple[PublicAdmin, ...], destinations: tuple[str, ...]) -> None:
    if any(IPv4Network(src).overlaps(IPv4Network(dst)) for grant in grants
           for src in grant.sources for dst in destinations):
        raise InputError("Public admin sources overlap a Direct destination.")


def _candidate(state: "MainVPN", options: Namespace) -> main_guard.Guard:
    guard = state.guard
    other = tuple(item for item in guard.public_admin if item.service != options.service)
    if options.public_admin_action == "enable":
        grant = _grant(options)
        try:
            updated = replace(guard, public_admin=tuple(sorted((*other, grant), key=lambda g: g.service)),
                              track_public_admin=True)
        except ValueError:
            raise InputError("Use a verified private uplink address and a distinct listener.") from None
        check_direct(updated.public_admin, guard.destinations)
        main_guard.require_uplink_rp_filter(grant.uplink)
        if not main_network.public_admin_path(grant.uplink, grant.address, grant.sources):
            raise VpnError("Public admin requires an assigned address and a verified private IPv4 gateway.")
        if not main_network.admin_listener(main_guard.PUBLIC_ADMIN_SERVICES[grant.service],
                                           grant.address, grant.port):
            raise VpnError("The requested service is not listening on the local IPv4 and TCP port.")
        return updated
    return replace(guard, public_admin=other)


def _verified(state: "MainVPN") -> int | None:
    index = main_guard.index(state.token, up_only=False)
    if bool(state.guard.public_admin) != main_guard.public_admin_route_present() or not (
        main_guard.protected(state.guard, state.token, index) and main_guard.routes_match(state.guard)
    ):
        raise VpnError("Main protection or public admin routing is unverified. Check local recovery.")
    return index


def validate_snapshot(snapshot: dict[str, Any]) -> None:
    if set(snapshot) != {"token", "before", "after"} or not main_guard.TOKEN.fullmatch(snapshot["token"]):
        raise ValueError("Invalid public admin snapshot")
    for key in ("before", "after"):
        main_guard.decode_public_admin(snapshot[key])


def verify(snapshot: dict[str, Any]) -> None:
    from vpn_manager.services import main_vpn

    state = main_vpn.require(snapshot["token"])
    if state.guard.public_admin != main_guard.decode_public_admin(snapshot["after"]):
        raise VpnError("Public admin settings changed. Roll back.")
    _verified(state)


def _install(state: "MainVPN", guard: main_guard.Guard, index: int | None) -> None:
    from vpn_manager.services import main_vpn

    if guard.public_admin:
        main_guard.public_admin_route(True)
    main_guard.firewall(guard, state.token, index)
    if not guard.public_admin:
        main_guard.public_admin_route(False)
    main_vpn.save(replace(state, guard=guard))


def restore(snapshot: dict[str, Any]) -> None:
    from vpn_manager.services import main_vpn

    state = main_vpn.require(snapshot["token"])
    before = main_guard.decode_public_admin(snapshot["before"])
    # A new grant may already have tagged connections before a crash or rollback.
    guard = replace(state.guard, public_admin=before, track_public_admin=True)
    _install(state, guard, main_guard.index(state.token, up_only=False))


def execute(options: Namespace) -> dict[str, Any]:
    from vpn_manager.services import main_vpn

    listing = options.public_admin_action == "list"
    preview = not listing and options.dry_run
    if listing or preview:
        with config.change_lock(config.LOCK_FILE, shared=True, create=False), recovery.preview_guard() as pending:
            if listing:
                state = main_vpn.current()
                return {"public_admin": _rules(state.guard.public_admin if state else ())}
            if pending:
                raise BusyError("Recovery pending. Confirm or roll back the transaction first.")
            state = main_vpn.require()
            _verified(state)
            candidate = _candidate(state, options)
            return {"public_admin": _rules(candidate.public_admin), "dry_run": True, "warning": WARNING}

    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    with config.change_lock(config.LOCK_FILE), recovery.main_operation():
        state = main_vpn.require()
        index = _verified(state)
        candidate = _candidate(state, options)
        report = {"public_admin": _rules(candidate.public_admin), "warning": WARNING}
        if candidate == state.guard:
            return report
        snapshot = {"token": state.token, "before": _rules(state.guard.public_admin),
                    "after": report["public_admin"]}

        def apply(_: str) -> dict[str, Any]:
            _install(state, candidate, index)
            verify(snapshot)
            return report

        return recovery.start_network({"public_admin": snapshot}, apply)
