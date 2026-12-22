import json

from vpn_manager.errors import VpnError
from vpn_manager.linux.commands import run
from vpn_manager.linux.socks import PROXY_FAILURE_MESSAGES

SYSTEMD_TIMEOUT_SECONDS = 45
WORKER_MESSAGES = PROXY_FAILURE_MESSAGES | {
    "VPN Manager: jaringan siap.",
    "VPN Manager: jaringan dibersihkan.",
    "VPN Manager: pengaturan jaringan gagal.",
    "VPN Manager: pembersihan gagal.",
    "VPN Manager: proxy siap.",
    "VPN Manager: proxy gagal.",
    "VPN Manager: penerusan sesi proxy gagal.",
}
MANAGER_RESULTS = {
    "timeout": "systemd: Layanan melewati batas waktu.",
    "exit-code": "systemd: Proses layanan keluar dengan kode gagal.",
    "signal": "systemd: Proses layanan berhenti karena sinyal.",
    "resources": "systemd: Layanan gagal menyiapkan sumber daya.",
    "protocol": "systemd: Layanan gagal melaporkan kesiapan.",
}
STOP_TIMEOUT_MESSAGES = {
    "Stopping timed out. Terminating.",
    "Stopping timed out. Killing.",
    "State 'stop-sigterm' timed out. Killing.",
    "State 'stop-sigterm' timed out. Skipping SIGKILL.",
    "State 'stop-sigterm' timed out. Aborting.",
}


def service_state(unit: str) -> str:
    result = run(["systemctl", "show", "--property=ActiveState", "--value", unit], check=False)
    state = result.stdout.decode("ascii", errors="replace").strip()
    if result.returncode or state not in {
        "active", "inactive", "failed", "activating", "deactivating", "reloading", "maintenance"
    }:
        raise VpnError("Status systemd tidak bisa dibaca. Periksa layanan di mesin Ubuntu.")
    return state


def change_services(action: str, *units: str) -> None:
    if action not in {"start", "stop", "restart"}:
        raise ValueError("Unexpected systemd action")
    try:
        run(["systemctl", action, *units], timeout_seconds=SYSTEMD_TIMEOUT_SECONDS)
    except VpnError:
        raise VpnError(
            "Unit VPN gagal dijalankan atau dihentikan. Jalankan vpn logs untuk profil terkait."
        ) from None
    if action == "stop" and any(service_state(unit) != "inactive" for unit in units):
        raise VpnError("Unit VPN belum berhenti normal. Periksa vpn logs untuk profil terkait.")


def _safe_event(record: dict, unit: str) -> str | None:
    message = record.get("MESSAGE")
    if record.get("_PID") == "1" and record.get("UNIT") == unit:
        if isinstance(message, str) and message.removeprefix(f"{unit}: ") in STOP_TIMEOUT_MESSAGES:
            return f"{unit} — systemd: Penghentian layanan melewati batas waktu."
        result = record.get("UNIT_RESULT")
        if isinstance(result, str) and result in MANAGER_RESULTS:
            return f"{unit} — {MANAGER_RESULTS[result]}"
    if (
        record.get("_SYSTEMD_UNIT") == unit
        and isinstance(message, str)
        and message in WORKER_MESSAGES
    ):
        return message
    return None


def read_journal(unit: str) -> list[str]:
    """Return fixed messages and structured systemd failures without exposing raw entries."""
    result = run([
        "journalctl", "--unit", unit, "--lines", "100", "--output", "json", "--no-pager",
        "--output-fields=MESSAGE,UNIT,UNIT_RESULT,_PID,_SYSTEMD_UNIT",
    ])
    events = []
    for line in result.stdout.decode(errors="replace").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and (event := _safe_event(record, unit)):
            events.append(event)
    return events
