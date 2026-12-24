"""Preview and apply replacements for an additional VPN profile."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from vpn_manager.errors import BusyError, InputError
from vpn_manager.linux.wireguard import format_endpoint
from vpn_manager.services import connections
from vpn_manager.services.private_keys import PrivateKey
from vpn_manager.services.profiles import Profile, ProfileStore, validate_label
from vpn_manager.wg_config import parse_wireguard


def _summary(profile: Profile, key: PrivateKey) -> dict[str, Any]:
    settings = profile.wireguard
    return {
        "endpoint": format_endpoint(settings.endpoint_host, settings.endpoint_port),
        "server_public_key": settings.peer_key,
        "key_name": key.name,
        "client_public_key": key.public_key,
        "label": profile.label,
    }


def change(
    store: ProfileStore, previous: Profile, verify: Callable[[Profile, bool], bool], *,
    data: bytes | None = None, saved_key: str | None = None, key_source: str | None = None,
    label: str | None = None, dry_run: bool, confirmation: str | None = None,
) -> dict[str, Any]:
    """Build the same candidate and preflight for both preview and apply under the change lock."""
    current, _ = store.keys.prepare(previous.wireguard.private_key, previous.name, automatic_name=True)
    settings = previous.wireguard if data is None else parse_wireguard(data, allow_missing_key=True)
    if saved_key is not None:
        key = store.keys.by_name(saved_key)
    elif key_source == "current" or not settings.private_key:
        if key_source == "file":
            raise InputError("The location file has no private key. Choose --keep-key or --key NAME.")
        key = current
    else:
        key, _ = store.keys.prepare(settings.private_key, previous.name, automatic_name=True)
        if key.public_key != current.public_key and key_source != "file":
            raise InputError("The file uses a different private key. Choose --keep-key, --use-file-key or --key NAME.")

    candidate = replace(
        previous, wireguard=replace(settings, private_key=key.value), key_id=key.public_key,
        label=previous.label if label is None else validate_label(label),
    )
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
    # Bind confirmation to the displayed change and live service state with public data only.
    token = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()[:16]
    if dry_run:
        return {**report, "dry_run": True, "confirmation": token}
    if confirmation is not None and confirmation != token:
        raise BusyError("The profile or its service state changed. Run the preview again.")
    if report["reconnect"] and confirmation is None:
        raise InputError("Preview the change and confirm it before reconnecting.")
    if changed:
        candidate = connections.replace_profile(store, previous, candidate, state, verify)
    return {**report, **candidate.public(), "dry_run": False}
