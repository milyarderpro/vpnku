"""Manage physical replies for public connections using the main VPN guard."""

from argparse import Namespace
from dataclasses import asdict, replace
from ipaddress import IPv4Address, IPv4Network
from typing import TYPE_CHECKING, Any

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError, VpnError
from vpn_manager.linux import direct, main_guard, main_network
from vpn_manager.linux.main_guard import PublicAdmin
from vpn_manager.services import recovery

if TYPE_CHECKING:
    from vpn_manager.services.main_vpn import MainVPN

WARNING = "Keep Tailscale or the provider console open and test a new public login."
AUTOMATIC_WARNING = (
    "Existing public IPv4 TCP and UDP services can remain reachable through the provider."
)


def _rules(grants: tuple[PublicAdmin, ...]) -> list[dict[str, Any]]:
    return [asdict(grant) for grant in grants]


def _grant(options: Namespace) -> PublicAdmin:
    try:
        sources = tuple(sorted({str(IPv4Network(value)) for value in options.source}))
        return PublicAdmin(
            options.service,
            options.interface,
            str(IPv4Address(options.local)),
            options.port,
            sources,
        )
    except ValueError:
        raise InputError(
            "Use a private local IPv4, a TCP port and approved remote IPv4 sources."
        ) from None


def check_direct(grants: tuple[PublicAdmin, ...], destinations: tuple[str, ...]) -> None:
    if any(
        IPv4Network(src).overlaps(IPv4Network(dst))
        for grant in grants
        for src in grant.sources
        for dst in destinations
    ):
        raise InputError("Public admin sources overlap a Direct destination.")


def _check_grant(grant: PublicAdmin) -> None:
    main_guard.require_uplink_rp_filter(grant.uplink)
    if not main_network.public_admin_path(grant.uplink, grant.address, grant.sources):
        raise VpnError(
            "Public admin requires an assigned address and a verified private IPv4 gateway."
        )
    if not main_network.admin_listener(
        main_guard.PUBLIC_ADMIN_SERVICES[grant.service], grant.address, grant.port
    ):
        raise VpnError("The requested service is not listening on the local IPv4 and TCP port.")


def _automatic_bindings(guard: main_guard.Guard) -> tuple[tuple[str, str], ...]:
    bindings = main_network.automatic_public_bindings(
        guard.uplinks, guard.local, direct.verified_gateways(guard.app, guard.apps)
    )
    if not bindings:
        raise VpnError(
            "Automatic Public Access requires a verified private IPv4 uplink and gateway."
        )
    main_guard.require_uplink_rp_filter(bindings[0][0])
    return bindings


def with_mode(guard: main_guard.Guard, mode: str | None) -> main_guard.Guard:
    bindings = _automatic_bindings(guard) if mode == "automatic" else ()
    if mode == "restricted" and guard.public_mode != mode:
        check_direct(guard.public_admin, guard.destinations)
        for grant in guard.public_admin:
            _check_grant(grant)
    return replace(
        guard,
        public_access_mode=mode,
        public_bindings=bindings,
        track_public_admin=guard.track_public_admin or bool(bindings),
    )


def verify_path(guard: main_guard.Guard) -> None:
    if guard.public_bindings and _automatic_bindings(guard) != guard.public_bindings:
        raise VpnError("Automatic Public Access uplink addresses changed. Roll back.")


def _candidate(guard: main_guard.Guard, options: Namespace) -> main_guard.Guard:
    if guard.public_mode == "automatic" or (
        guard.public_mode == "disabled"
        and guard.public_admin
        and options.public_admin_action == "enable"
    ):
        raise InputError("Use vpn public-access set restricted before changing individual grants.")
    other = tuple(item for item in guard.public_admin if item.service != options.service)
    if options.public_admin_action == "enable":
        grant = _grant(options)
        try:
            updated = replace(
                guard,
                public_access_mode="restricted",
                public_admin=tuple(sorted((*other, grant), key=lambda g: g.service)),
                track_public_admin=True,
            )
        except ValueError:
            raise InputError(
                "Use a verified private uplink address and a distinct listener."
            ) from None
        check_direct(updated.public_admin, guard.destinations)
        _check_grant(grant)
        return updated
    return (
        replace(guard, public_admin=other, public_access_mode=guard.public_mode)
        if (other != guard.public_admin)
        else guard
    )


def _verified(state: "MainVPN") -> int | None:
    index = main_guard.index(state.token, up_only=False)
    replies = state.guard.public_replies and not state.guard.passthrough
    if replies != main_guard.public_admin_route_present() or not (
        main_guard.protected(state.guard, state.token, index)
        and main_guard.routes_match(state.guard)
    ):
        raise VpnError(
            "Main protection or public admin routing is unverified. Check local recovery."
        )
    return index


def _settings(guard: main_guard.Guard) -> dict[str, Any]:
    return {
        "mode": guard.public_mode,
        "grants": _rules(guard.public_admin),
        "bindings": [list(binding) for binding in guard.public_bindings],
    }


def _decode_settings(settings: Any) -> dict[str, Any]:
    if isinstance(settings, list):  # 5B recovery journal
        return {
            "public_admin": main_guard.decode_public_admin(settings),
            "public_bindings": (),
            "public_access_mode": "restricted" if settings else "disabled",
        }
    if (
        set(settings) != {"mode", "grants", "bindings"}
        or settings["mode"] not in config.PUBLIC_ACCESS_MODES
    ):
        raise ValueError("Invalid public access settings")
    return {
        "public_admin": main_guard.decode_public_admin(settings["grants"]),
        "public_bindings": tuple(tuple(binding) for binding in settings["bindings"]),
        "public_access_mode": settings["mode"],
    }


def validate_snapshot(snapshot: dict[str, Any]) -> None:
    keys = set(snapshot)
    if keys not in ({"token", "before", "after"}, {"token", "before", "after", "defaults"}):
        raise ValueError("Invalid public admin snapshot")
    if "defaults" in snapshot:
        defaults = snapshot["defaults"]
        if (
            len(defaults) != 2
            or defaults[0] not in (*config.PUBLIC_ACCESS_MODES, None)
            or (defaults[1] not in config.PUBLIC_ACCESS_MODES)
        ):
            raise ValueError("Invalid Public Access default")
        if snapshot["token"] is None and snapshot["before"] is None and snapshot["after"] is None:
            return
    if not main_guard.TOKEN.fullmatch(snapshot["token"]):
        raise ValueError("Invalid public admin token")
    for key in ("before", "after"):
        _decode_settings(snapshot[key])


def verify(snapshot: dict[str, Any]) -> None:
    from vpn_manager.services import main_vpn

    if "defaults" in snapshot and config.public_access_default() != snapshot["defaults"][1]:
        raise VpnError("Saved Public Access mode changed. Roll back.")
    if snapshot["token"] is not None:
        state = main_vpn.require(snapshot["token"])
        settings = _decode_settings(snapshot["after"])
        if (
            state.guard.public_admin != settings["public_admin"]
            or state.guard.public_mode != settings["public_access_mode"]
            or state.guard.public_bindings != settings["public_bindings"]
        ):
            raise VpnError("Public Access settings changed. Roll back.")
        _verified(state)
        verify_path(state.guard)


def _install(state: "MainVPN", guard: main_guard.Guard, index: int | None) -> None:
    from vpn_manager.services import main_vpn

    replies = guard.public_replies and not guard.passthrough
    if replies:
        main_guard.public_admin_route(True)
    main_guard.firewall(guard, state.token, index)
    if not replies:
        main_guard.public_admin_route(False)
    main_vpn.save(replace(state, guard=guard))


def restore(snapshot: dict[str, Any]) -> None:
    from vpn_manager.services import main_vpn

    if snapshot["token"] is not None:
        state = main_vpn.require(snapshot["token"])
        # A new policy may already have tagged connections before a crash or rollback.
        guard = replace(
            state.guard, **_decode_settings(snapshot["before"]), track_public_admin=True
        )
        _install(state, guard, main_guard.index(state.token, up_only=False))
    if "defaults" in snapshot:
        config.save_public_access_default(snapshot["defaults"][0])


def execute(
    options: Namespace,
    *,
    expected_mode: str | None = None,
    expected_main: bool | None = None,
) -> dict[str, Any]:
    from vpn_manager.services import main_vpn

    mode_command = options.command == "public-access"
    listing = (
        options.public_access_action == "show"
        if mode_command
        else options.public_admin_action == "list"
    )
    if listing or options.dry_run:
        with (
            config.change_lock(config.LOCK_FILE, shared=True, create=False),
            recovery.preview_guard() as pending,
        ):
            if pending and not listing:
                raise BusyError("Recovery pending. Confirm or roll back the transaction first.")
            if listing:
                state = main_vpn.current()
                if mode_command:
                    return _mode_report(
                        state.guard if state else None, config.public_access_default()
                    )
                if state is None:
                    return {"public_admin": []}
                guard = state.guard
                report: dict[str, Any] = {"public_admin": _rules(guard.public_admin)}
                if guard.public_mode == "automatic" or (
                    guard.public_mode == "disabled" and guard.public_admin
                ):
                    report["public_access"] = guard.public_mode
                    if guard.public_admin:
                        report["warning"] = "Saved grants apply only in Restricted mode."
                return report
            return _change(
                options,
                mode_command,
                dry_run=True,
                expected_mode=expected_mode,
                expected_main=expected_main,
            )

    config.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    with config.change_lock(config.LOCK_FILE), recovery.main_operation():
        return _change(
            options,
            mode_command,
            dry_run=False,
            expected_mode=expected_mode,
            expected_main=expected_main,
        )


def _mode_report(guard: main_guard.Guard | None, default: str | None) -> dict[str, Any]:
    return {
        "public_access": guard.public_mode if guard else default or "disabled",
        "main_configured": guard is not None,
    }


def _change(
    options: Namespace,
    mode_command: bool,
    *,
    dry_run: bool,
    expected_mode: str | None = None,
    expected_main: bool | None = None,
) -> dict[str, Any]:
    from vpn_manager.services import main_vpn

    state = main_vpn.current() if mode_command else main_vpn.require()
    before = state.guard if state else None
    index = _verified(state) if state else None
    snapshot: dict[str, Any] = {"token": state.token if state else None}
    if mode_command:
        default, mode = config.public_access_default(), options.mode
        if expected_mode is not None and (
            (state is not None) != expected_main
            or _mode_report(before, default)["public_access"] != expected_mode
        ):
            raise BusyError("Public Access changed. Open its preview again.")
        candidate = with_mode(before, mode) if before else None
        report = _mode_report(candidate, mode)
        report["warning"] = f"{AUTOMATIC_WARNING} {WARNING}" if mode == "automatic" else WARNING
        snapshot["defaults"] = [default, mode]
    else:
        candidate = _candidate(state.guard, options)
        default = mode = None
        report = {"public_admin": _rules(candidate.public_admin), "warning": WARNING}
    if dry_run:
        return {**report, "dry_run": True}
    if candidate == before and default == mode:
        return report
    snapshot.update(
        before=_settings(before) if before else None,
        after=_settings(candidate) if candidate else None,
    )

    def apply(_: str) -> dict[str, Any]:
        if state and candidate != before:
            _install(state, candidate, index)
        if default != mode:
            config.save_public_access_default(mode)
        verify(snapshot)
        return report

    return recovery.start_network(
        {"public_admin": snapshot},
        apply,
        include_deadline=expected_mode is not None,
    )
