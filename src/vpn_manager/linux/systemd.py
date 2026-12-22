from vpn_manager.errors import VpnError
from vpn_manager.linux.commands import run

SYSTEMD_TIMEOUT_SECONDS = 45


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


def read_journal(unit: str) -> list[str]:
    """Return only the fixed runtime messages that the package generates."""
    result = run(["journalctl", "--unit", unit, "--lines", "100", "--output", "cat", "--no-pager"])
    safe_lines = {"VPN Manager: jaringan siap.", "VPN Manager: jaringan dibersihkan.",
                  "VPN Manager: pengaturan jaringan gagal.", "VPN Manager: pembersihan gagal.",
                  "VPN Manager: proxy siap.", "VPN Manager: proxy gagal.",
                  "VPN Manager: port proxy lokal sudah digunakan."}
    return [line for line in result.stdout.decode(errors="replace").splitlines()
            if line in safe_lines]
