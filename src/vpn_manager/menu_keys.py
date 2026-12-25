"""Select, add and manage saved private keys without exposing their values."""

from vpn_manager.menu_terminal import Choice, Request, Terminal
from vpn_manager.menu_views import fields, title
from vpn_manager.output import Report
from vpn_manager.services.private_keys import validate_name
from vpn_manager.wg_config import validate_private_key


def _key_choices(keys: list[Report], online: set[str], current: str | None = None) -> list[Choice]:
    return [
        (
            key["public_key"],
            f"{key['name']}  ·  {key['public_key'][:8]}  ·  "
            f"{len(key['profiles'])} profiles / {len(online.intersection(key['profiles']))} active"
            + ("  (current)" if key["name"] == current else ""),
        )
        for key in keys
    ]


def select_key(
    ui: Terminal,
    request: Request,
    online: set[str],
    *,
    heading: str,
    current: str | None = None,
    allow_add: bool = True,
) -> tuple[str, Report | None]:
    keys = request("keys", "list")["keys"]
    choices = _key_choices(keys, online, current)
    selected = next((key["public_key"] for key in keys if key["name"] == current), "")
    ui.draw(title(heading), *(["No saved private keys"] if not keys else []))
    if allow_add:
        choices.append((":add", "+ Add private key"))
    choice = ui.choose([*choices, (":back", "Back")], selected=selected, search=len(keys) > 10)
    if choice == ":add":
        return "add", None
    key = next((key for key in keys if key["public_key"] == choice), None)
    return ("saved", key) if key else ("back", None)


def read_new_key(ui: Terminal) -> tuple[str, bytes] | None:
    name = ui.input("New private key name")
    if name is None:
        return None
    name = validate_name(name.strip())
    value = ui.secret("WireGuard private key (hidden)")
    if value is None:
        return None
    return name, (validate_private_key(value.strip()) + "\n").encode("ascii")


def use_existing_key(ui: Terminal, key: Report) -> bool:
    return ui.confirm("Private key already saved", "Use existing key", key["name"])


def add_key(ui: Terminal, request: Request, change: Request) -> Report | None:
    entry = read_new_key(ui)
    if entry is None:
        return None
    name, data = entry
    preview = request("menu-data", "key-preview", "keys", "add", name, data=data)
    key = preview["key"]
    if not preview["created"]:
        return key if use_existing_key(ui, key) else None
    if not ui.confirm(
        "SAVE PRIVATE KEY",
        "Save private key",
        fields({"Name": key["name"], "Key ID": key["public_key"][:8]}),
    ):
        return None
    result = change("keys", "add", name, data=data)
    key = result["key"]
    ui.message(
        "Private key saved" if result["created"] else "Private key already saved", key["name"]
    )
    return key


def private_keys(ui: Terminal, request: Request, change: Request, online: set[str]) -> None:
    while True:
        action, key = select_key(ui, request, online, heading="PRIVATE KEYS")
        if action == "back":
            return
        if action == "add":
            add_key(ui, request, change)
        elif key is not None:
            _key_detail(ui, request, change, key, online)


def _key_detail(
    ui: Terminal, request: Request, change: Request, key: Report, online: set[str]
) -> None:
    identity = key["public_key"]
    args = ("menu-data", "key-manage", identity, "keys")
    key = request(*args, "info", key["name"])["key"]
    name = key["name"]
    profiles = key["profiles"]
    ui.draw(
        title(f"PRIVATE KEY · {name}"),
        fields(
            {
                "Key ID": identity[:8],
                "Profiles": len(profiles),
                "Active": len(online.intersection(profiles)),
            }
        ),
        *(
            f"{profile} · {'Online' if profile in online else 'Not verified online'}"
            for profile in profiles
        ),
    )
    options = [("rename", "Rename")]
    if not profiles:
        options.append(("delete", "Delete"))
    else:
        ui.console.print("Remove profile references before deleting this key.")
    option = ui.choose([*options, ("back", "Back")])
    if option == "rename":
        value = ui.input("New private key name", value=name)
        if value is not None and (new_name := validate_name(value.strip())) != name:
            change(*args, "rename", name, new_name)
            ui.message("Private key renamed", new_name)
    elif option == "delete" and ui.confirm(
        f"Delete private key {name}?", "Delete private key", fields({"Key ID": identity[:8]})
    ):
        change(*args, "delete", name)
        ui.message("Private key deleted", name)
