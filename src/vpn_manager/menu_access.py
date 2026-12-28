"""Public Access preview and the existing recovery transaction's decision screen."""

from rich.text import Text

from vpn_manager.config import PUBLIC_ACCESS_MODES
from vpn_manager.errors import VpnError
from vpn_manager.menu_terminal import Request, Terminal, one_line, remaining_seconds
from vpn_manager.menu_views import fields, title
from vpn_manager.messages import error_text
from vpn_manager.output import Report

MODE_IMPACT = {
    "automatic": "Existing public IPv4 TCP and UDP services can remain reachable through the provider.",
    "restricted": "Public SSH and XRDP replies use only saved service and source grants.",
    "disabled": "Public replies lose the VPN bypass. Tailscale and local administration stay available.",
}


def public_access(ui: Terminal, request: Request, change: Request) -> None:
    current = request("public-access", "show")
    mode = current["public_access"]
    choices = [
        (value, f"{value.capitalize()} (current)" if value == mode else value.capitalize())
        for value in PUBLIC_ACCESS_MODES
    ]
    selected = mode
    while True:
        ui.draw(title("PUBLIC ACCESS"), fields({"Current mode": mode.capitalize()}))
        candidate = ui.choose([*choices, ("back", "Back")], selected=selected)
        if candidate is None or candidate in {mode, "back"}:
            return

        scope = "main" if current["main_configured"] else "default"
        command = ["menu-data", "access", mode, scope, "public-access", "set", candidate]
        preview = request(*command, "--dry-run")
        approved = ui.confirm(
            "PUBLIC ACCESS PREVIEW",
            "Apply temporarily",
            fields({"From": mode.capitalize(), "To": candidate.capitalize()}),
            (
                "Applies to the main VPN."
                if preview["main_configured"]
                else "Saved for the next main VPN activation."
            ),
            MODE_IMPACT[candidate],
            preview.get("warning", ""),
        )
        if approved is not None:
            break
        selected = candidate
    if not approved:
        return
    result = change(*command, "--apply")
    if result.get("transaction_state") == "pending":
        decide(ui, request, result)
    else:
        ui.notice("Public Access is already set", result["public_access"].capitalize())


def decide(
    ui: Terminal,
    request: Request,
    transaction: Report,
    *,
    subject: str = "Public Access",
    instructions: str = "Test a new login before saving. Keep Tailscale or the provider console open.",
) -> None:
    heading = subject.upper()
    if "public_access" in transaction:
        heading += f" · {transaction['public_access'].capitalize()}"
    deadline = transaction["deadline_ns"]
    transaction_id = transaction["transaction_id"]
    notice = ""
    while remaining_seconds(deadline):
        ui.draw("", title(heading), instructions, Text(one_line(notice), style="yellow"))
        with ui.countdown(deadline):
            action = ui.choose(
                [("restore", "Restore"), ("save", "Save")],
                hint="Esc Leave to timer",
                timeout_seconds=remaining_seconds(deadline),
            )
        if action is None or not remaining_seconds(deadline):
            break
        try:
            result = request("confirm" if action == "save" else "rollback", transaction_id)
        except VpnError as error:
            notice = error_text(str(error))
            continue
        status = "saved" if result["transaction_state"] == "confirmed" else "restored"
        ui.notice(f"{subject} {status}")
        return
    ui.notice(
        "Automatic recovery is scheduled",
        "The existing system timer will restore the previous settings if the transaction is pending.",
    )
