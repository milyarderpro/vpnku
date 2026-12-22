import os

from vpn_manager.config import owner_uid
from vpn_manager.errors import PermissionError


def check_owner() -> None:
    """Accept an installed owner's sudo request or a direct root invocation."""
    if os.geteuid() != 0:
        raise PermissionError("Operasi ini memerlukan akses admin VPN Manager.")
    caller = os.environ.get("SUDO_UID")
    if caller is not None and caller != str(owner_uid()):
        raise PermissionError("Hanya pemilik VPN Manager yang boleh menjalankan operasi ini.")
