"""Manage Direct rules from their existing CLI reports."""

from vpn_manager.menu_access import decide
from vpn_manager.menu_terminal import Request, Terminal, one_line
from vpn_manager.menu_views import fields, title
from vpn_manager.output import Report
from vpn_manager.services.exclusions import Rule, Rules

KINDS = {"app": "Application", "ip": "IP address", "subnet": "Subnet"}


def exclusions(ui: Terminal, request: Request, change: Request) -> None:
    apps = {app["id"]: app for app in request("exclude", "apps")["applications"]}
    while True:
        report = request("exclude", "list")
        rules = {str(rule["id"]): rule for rule in report["exclusions"]}
        ui.draw(title("EXCLUDE"), report["warning"], *(["No rules"] if not rules else []))
        choices = [
            (
                identifier,
                (f"{identifier}  {KINDS[rule['type']]}  {_target(rule, apps)}  ·  {_status(rule)}"),
            )
            for identifier, rule in rules.items()
        ]
        action = ui.choose(
            [
                *choices,
                (":app", "+ Add application"),
                (":ip", "+ Add IP address"),
                (":subnet", "+ Add subnet"),
                (":back", "Back"),
            ],
            search=len(choices) > 10,
        )
        if action is None or action == ":back":
            return
        if action in rules:
            _rule_action(ui, request, change, rules[action], apps, report["warning"])
        else:
            _add_rule(
                ui, request, change, action[1:], apps, list(rules.values()), report["warning"]
            )


def _target(rule: Report, apps: dict[str, Report]) -> str:
    app = apps.get(rule["target"])
    return one_line(app["name"] if app else rule["target"])


def _status(rule: Report) -> str:
    return "Enabled" if rule["enabled"] else "Disabled"


def _app_choice(ui: Terminal, apps: dict[str, Report]) -> str | None:
    ui.draw(title("SELECT APPLICATION"), *(["No installed applications found"] if not apps else []))
    options = []
    for app in sorted(apps.values(), key=lambda item: (item["name"].casefold(), item["id"])):
        label = f"{one_line(app['name'])} · {one_line(app['id'])}"
        if app["unavailable"]:
            label += f" · Unavailable: {one_line(app['unavailable'])}"
        options.append((app["id"], label))
    target = ui.choose([*options, (":back", "Back")], search=bool(options))
    if target is None or target == ":back":
        return None
    if apps[target]["unavailable"]:
        ui.message("Application unavailable", one_line(apps[target]["unavailable"]))
        return None
    return target


def _add_rule(
    ui: Terminal,
    request: Request,
    change: Request,
    kind: str,
    apps: dict[str, Report],
    rows: list[Report],
    warning: str,
) -> None:
    target = _app_choice(ui, apps) if kind == "app" else ui.input(f"IPv4 {KINDS[kind].lower()}")
    if target is None:
        return
    target = target.strip()
    rules = tuple(Rule(**row) for row in rows)
    candidate = Rules(max((rule.id for rule in rules), default=0) + 1, rules)
    rule = candidate.change("add", kind=kind, target=target).rules[-1]
    values = {"Type": KINDS[kind], "Target": _target({"target": target}, apps)}
    if kind == "app":
        values["Desktop ID"] = target
    if kind == "subnet":
        network = rule.network()
        assert network is not None
        values.update(
            {
                "Range": f"{network.network_address} – {network.broadcast_address}",
                "Addresses": network.num_addresses,
            }
        )
    if ui.confirm("ADD DIRECT RULE", "Add", fields(values), warning):
        result = change("exclude", "add", kind, target)
        _result(ui, request, result, restart_app=kind == "app")


def _rule_action(
    ui: Terminal,
    request: Request,
    change: Request,
    rule: Report,
    apps: dict[str, Report],
    warning: str,
) -> None:
    toggle = "disable" if rule["enabled"] else "enable"
    name = _target(rule, apps)
    values = {"Target": name, "Type": KINDS[rule["type"]], "Path": "Direct", "Rule": _status(rule)}
    if rule["type"] == "app":
        values["Desktop ID"] = rule["target"]
    ui.draw(title(f"DIRECT RULE · {rule['id']}"), fields(values), warning)
    action = ui.choose([(toggle, toggle.capitalize()), ("remove", "Remove"), ("back", "Back")])
    if action not in {toggle, "remove"}:
        return
    notes = (
        ["Save your work first. A running Direct application may close."]
        if rule["type"] == "app" and rule["enabled"]
        else []
    )
    if ui.confirm(
        f"{action.capitalize()} Direct rule {rule['id']}?",
        action.capitalize(),
        name,
        warning,
        *notes,
    ):
        result = change("exclude", action, str(rule["id"]))
        _result(ui, request, result, restart_app=rule["type"] == "app" and action == "enable")


def _result(ui: Terminal, request: Request, result: Report, *, restart_app: bool) -> None:
    if result.get("transaction_state") == "pending":
        decide(
            ui,
            request,
            result,
            subject="Direct rules",
            instructions="Check the affected connection before saving.",
        )
    else:
        notes = (
            ["Close existing processes, then reopen the app from the XFCE menu."]
            if restart_app
            else []
        )
        ui.message("Direct rules saved", *notes)
