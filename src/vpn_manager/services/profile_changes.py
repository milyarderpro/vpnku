"""Preview and apply replacements for an additional VPN profile."""

import hmac
import json
from collections.abc import Callable
from dataclasses import asdict, fields, replace
from typing import Any

from vpn_manager import config
from vpn_manager.errors import BusyError, InputError
from vpn_manager.linux.wireguard import format_endpoint
from vpn_manager.services import connections, main_vpn
from vpn_manager.services.private_keys import PrivateKey
from vpn_manager.services.profiles import Profile, ProfileStore, validate_label
from vpn_manager.wg_config import WireGuardConfig, parse_wireguard


class KeyChoiceRequired(InputError):
    """The replacement file and the profile contain different keys."""


def _summary(profile: Profile, key: PrivateKey) -> dict[str, Any]:
    settings = profile.wireguard
    return {
        "endpoint": format_endpoint(settings.endpoint_host, settings.endpoint_port),
        "server_public_key": settings.peer_key,
        "key_name": key.name,
        "client_public_key": key.public_key,
        "label": profile.label,
    }


def _effective_settings(settings: WireGuardConfig) -> dict[str, Any]:
    # The parsed fields determine the connection. The original file text does not.
    return {
        field.name: getattr(settings, field.name) for field in fields(settings) if field.compare
    }


def health_config_id(profile: Profile, key: bytes) -> str:
    """Bind a menu observation to effective settings while keeping them in admin."""
    settings = (
        profile.name,
        profile.key_id,
        _effective_settings(profile.wireguard),
        profile.port,
        profile.replacement_pending,
    )
    payload = json.dumps(settings, sort_keys=True).encode()
    return hmac.digest(key, b"menu-health\0" + payload, "sha256").hex()


def _confirmation_token(
    report: dict[str, Any],
    before: WireGuardConfig,
    after: WireGuardConfig,
    state: connections.ReplacementState,
    main: tuple[main_vpn.MainVPN, main_vpn.MainVPN] | None = None,
) -> str:
    # Authenticate the complete state with a separate server-side secret. Only the tag leaves admin.
    payload = {
        "summary": report,
        "before": _effective_settings(before),
        "after": _effective_settings(after),
        "services": asdict(state),
        "main": [asdict(item) for item in main] if main else None,
    }
    data = json.dumps(payload, sort_keys=True).encode()
    return hmac.digest(config.profile_confirmation_key(), data, "sha256").hex()[:16]


def change(
    store: ProfileStore,
    previous: Profile,
    verify: Callable[[Profile, bool], bool],
    *,
    data: bytes | None = None,
    saved_key: str | None = None,
    key_source: str | None = None,
    label: str | None = None,
    dry_run: bool,
    confirmation: str | None = None,
    main: main_vpn.MainVPN | None = None,
) -> dict[str, Any]:
    """Build the same candidate and preflight for both preview and apply under the change lock."""
    current, _ = store.keys.prepare(
        previous.wireguard.private_key, previous.name, automatic_name=True
    )
    settings = previous.wireguard if data is None else parse_wireguard(data, allow_missing_key=True)
    if saved_key is not None:
        key = store.keys.by_name(saved_key)
    elif key_source == "current" or not settings.private_key:
        if key_source == "file":
            raise InputError(
                "The location file has no private key. Choose --keep-key or --key NAME."
            )
        key = current
    else:
        key, _ = store.keys.prepare(settings.private_key, previous.name, automatic_name=True)
        if key.public_key != current.public_key and key_source != "file":
            raise KeyChoiceRequired(
                "The file uses a different private key. Choose --keep-key, --use-file-key or --key NAME."
            )

    candidate = replace(
        previous,
        wireguard=replace(settings, private_key=key.value),
        key_id=key.public_key,
        label=previous.label if label is None else validate_label(label),
    )
    if main:
        updated_main = main_vpn.prepare_change(main, previous, candidate, store)
        active = main_vpn.main_guard.index(main.token) is not None
        state = connections.ReplacementState("active" if active else "inactive", None, False)
    else:
        updated_main = None
        state = connections.prepare_replacement(store, candidate)
    changed = previous.wireguard != candidate.wireguard or previous.label != candidate.label
    report = {
        **previous.public(),
        "before": _summary(previous, current),
        "after": _summary(candidate, key),
        "changed": changed,
        "reconnect": changed and state.active,
        "proxy_requested": state.proxy_requested,
        "proxy_active": state.proxy_active,
    }
    if dry_run or confirmation is not None:
        token = _confirmation_token(
            report,
            previous.wireguard,
            candidate.wireguard,
            state,
            (main, updated_main) if main and updated_main else None,
        )
        if dry_run:
            return {**report, "dry_run": True, "confirmation": token}
        if not hmac.compare_digest(confirmation, token):
            raise BusyError("The profile or its service state changed. Run the preview again.")
    if report["reconnect"] and confirmation is None:
        raise InputError("Preview the change and confirm it before reconnecting.")
    if changed:
        if main and updated_main:
            return {
                **report,
                **main_vpn.replace_profile(store, previous, candidate, main, updated_main),
                "dry_run": False,
            }
        candidate = connections.replace_profile(store, previous, candidate, state, verify)
    return {**report, **candidate.public(), "dry_run": False}
