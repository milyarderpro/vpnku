"""Select, add and manage saved private keys without exposing their values."""

from vpn_manager.errors import VpnError
from vpn_manager.menu_terminal import Choice, Request, Terminal, report_error
from vpn_manager.menu_views import fields, title
from vpn_manager.output import Report
from vpn_manager.services.private_keys import validate_name
from vpn_manager.wg_config import validate_private_key


def _key_choices(
    keys: list[Report], online: set[str], current: str | None, width: int
) -> list[Choice]:
    choices = []
    for key in keys:
        name = key["name"]
        identity = key["public_key"]
        active = len(online.intersection(key["profiles"]))
        count = len(key["profiles"])
        label = f"{name}  ·  {identity[:8]}  ·  {count} profiles / {active} active"
        if name == current:
            label += "  (current)"
        if len(label) > width - 3:
            marker = "* " if name == current else ""
            label = f"{active}/{count} active · {marker}{name} · {identity[:8]}"
        choices.append((identity, label))
    return choices


def select_key(
    ui: Terminal,
    request: Request,
    online: set[str],
    *,
    heading: str,
    current: str | None = None,
    allow_add: bool = True,
    allow_rename: bool = False,
    selected: str = "",
    neighbors: list[str] | None = None,
) -> tuple[str, Report | None]:
    keys = request("keys", "list")["keys"]
    choices = _key_choices(keys, online, current, ui.console.width)
    if neighbors is not None:
        neighbors[:] = [key["public_key"] for key in keys]
    if not selected:
        selected = next((key["public_key"] for key in keys if key["name"] == current), "")
    ui.draw(title(heading), *(["No saved private keys"] if not keys else []))
    if allow_add:
        choices.append((":add", "+ Add private key"))
    if allow_rename and keys:
        choices.append((":rename", "Rename saved key"))
    choice = ui.choose(
        [*choices, (":back", "Back")], selected=selected, search=len(keys) > 10, search_id=heading
    )
    if choice in {":add", ":rename"}:
        return choice[1:], None
    key = next((key for key in keys if key["public_key"] == choice), None)
    return ("saved", key) if key else ("back", None)


def read_new_key(ui: Terminal) -> tuple[str, bytes] | None:
    name = ""
    while True:
        entry = ui.input("New private key name", value=name)
        if entry is None:
            return None
        name = validate_name(entry.strip())
        value = ui.secret("WireGuard private key (hidden)")
        if value is not None:
            return name, (validate_private_key(value.strip()) + "\n").encode("ascii")


def use_existing_key(ui: Terminal, key: Report) -> bool:
    return ui.confirm("Private key already saved", "Use existing key", key["name"])


def add_key(ui: Terminal, request: Request) -> Report | None:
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
    return request("keys", "add", name, data=data)["key"]


def rename_key(ui: Terminal, request: Request, key: Report) -> Report | None:
    name = key["name"]
    value = ui.input("New private key name", value=name)
    if value is None or (new_name := validate_name(value.strip())) == name:
        return None
    return request("menu-data", "key-manage", key["public_key"], "keys", "rename", name, new_name)[
        "key"
    ]


def private_keys(ui: Terminal, request: Request, online: set[str]) -> None:
    selected = ""
    identities: list[str] = []
    while True:
        action, key = select_key(
            ui, request, online, heading="PRIVATE KEYS", selected=selected, neighbors=identities
        )
        if action == "back":
            return
        try:
            if action == "add":
                selected = ":add"
                if (key := add_key(ui, request)) is not None:
                    selected = key["public_key"]
                    ui.notice(f"Private key · {key['name']}")
            elif key is not None:
                selected = key["public_key"]
                if _key_detail(ui, request, key, online):
                    index = identities.index(selected)
                    identities.pop(index)
                    selected = identities[min(index, len(identities) - 1)] if identities else ":add"
        except VpnError as error:
            report_error(ui, error)


def _key_detail(ui: Terminal, request: Request, key: Report, online: set[str]) -> bool:
    identity = key["public_key"]
    args = ("menu-data", "key-manage", identity, "keys")
    key = request(*args, "info", key["name"])["key"]
    selected = ""
    notice = ""
    while True:
        name = key["name"]
        profiles = key["profiles"]
        references = [
            f"{profile} · {'Online' if profile in online else 'Not verified online'}"
            for profile in profiles
        ]
        overflow = len(profiles) > max(1, ui.console.height - 11)
        ui.draw(
            title(f"PRIVATE KEY · {name}"),
            fields(
                {
                    "Key ID": identity[:8],
                    "Profiles": len(profiles),
                    "Active": len(online.intersection(profiles)),
                }
            ),
            *([] if overflow else references),
            notice,
        )
        options = [("rename", "Rename")]
        if overflow:
            options.append(("references", "View profiles"))
        if not profiles:
            options.append(("delete", "Delete"))
        else:
            ui.console.print("Remove profile references before deleting this key.")
        option = ui.choose([*options, ("back", "Back")], selected=selected)
        if option in {None, "back"}:
            return False
        selected = option
        notice = ""
        try:
            if option == "references":
                ui.page(f"PROFILES · {name}", *references)
            elif option == "rename":
                if (renamed := rename_key(ui, request, key)) is not None:
                    key = renamed
                    notice = "Private key renamed"
                    selected = "rename"
            elif ui.confirm(
                f"Delete private key {name}?",
                "Delete private key",
                fields({"Key ID": identity[:8]}),
            ):
                request(*args, "delete", name)
                ui.notice("Private key deleted", name)
                return True
        except VpnError as error:
            report_error(ui, error)
