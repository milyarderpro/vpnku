"""English terminal messages for the existing journal and JSON vocabulary."""

import re

from vpn_manager.errors import ReconnectIssue

EVENTS = {
    **{f"Reconnect — {issue}": ("WARN", str(issue)) for issue in ReconnectIssue},
    "VPN Manager: automatic connection check failed.": ("ERROR", "Reconnect check failed"),
    "VPN Manager: endpoint DNS failed.": ("ERROR", "Endpoint DNS failed"),
    "VPN Manager: jaringan siap.": ("INFO", "Connected"),
    "VPN Manager: jaringan dibersihkan.": ("INFO", "Disconnected"),
    "VPN Manager: proxy siap.": ("INFO", "Listening"),
    "VPN Manager: pengaturan jaringan gagal.": ("ERROR", "Network setup failed"),
    "VPN Manager: pembersihan gagal.": ("ERROR", "Cleanup failed"),
    "VPN Manager: proxy gagal.": ("ERROR", "Proxy failed"),
    "VPN Manager: penerusan sesi proxy gagal.": ("WARN", "Session failed"),
    "VPN Manager: port proxy lokal sudah digunakan.": ("ERROR", "Port in use"),
    "VPN Manager: relay melewati batas waktu berhenti.": ("ERROR", "Relay stop timeout"),
    "VPN Manager: microsocks melewati batas waktu berhenti.": ("ERROR", "SOCKS stop timeout"),
    "systemd: Penghentian layanan melewati batas waktu.": ("ERROR", "Stop timeout"),
    "systemd: Layanan melewati batas waktu.": ("ERROR", "Service timeout"),
    "systemd: Proses layanan keluar dengan kode gagal.": ("ERROR", "Process failed"),
    "systemd: Proses layanan berhenti karena sinyal.": ("ERROR", "Stopped by signal"),
    "systemd: Layanan gagal menyiapkan sumber daya.": ("ERROR", "Resources unavailable"),
    "systemd: Layanan gagal melaporkan kesiapan.": ("ERROR", "Startup failed"),
}
ERRORS = {
    "Jalankan vpn import atau vpn replace tanpa sudo.": "Run import or replace without sudo.",
    "Komponen admin belum terpasang. Jalankan bash scripts/install.sh.": "Run bash scripts/install.sh.",
    "Komponen admin tidak mengembalikan hasil yang valid.": "Invalid admin response.",
    "Pilih berkas konfigurasi WireGuard biasa.": "Select a regular WireGuard file.",
    "Nama server WireGuard tidak valid.": "Invalid WireGuard server name.",
    "Address, DNS atau AllowedIPs WireGuard tidak valid.": "Invalid address, DNS or AllowedIPs.",
    "Gunakan satu bagian Interface dan satu Peer.": "Expected one Interface and one Peer.",
    "Konfigurasi WireGuard memuat nilai kosong atau berulang.": "Empty or duplicate setting.",
    "Profil memerlukan alamat IPv4 dan AllowedIPs 0.0.0.0/0.": "Set IPv4 and AllowedIPs 0.0.0.0/0.",
    "Label harus berupa teks biasa, maksimal 80 karakter.": "Use a plain label up to 80 characters.",
    "DNS harus berisi 1 sampai 3 alamat resolver non-loopback.": "Use 1–3 non-loopback DNS servers.",
    "Nama endpoint tidak ditemukan. Periksa berkas dan DNS host.": "Check endpoint and host DNS.",
    "Penggantian gagal. Konfigurasi sebelumnya dipulihkan.": "Replace failed. Previous config restored.",
    "Port gagal diganti. Pengaturan sebelumnya dipulihkan.": "Port change failed. Settings restored.",
    "Ada pemulihan profil tertunda. Jalankan vpn down untuk profil ini.": "Recovery pending. Run vpn down for this profile.",
    "Status systemd tidak bisa dibaca. Periksa layanan di mesin Ubuntu.": "Cannot read systemd status.",
    "Layanan profil sedang berubah. Coba lagi setelah status stabil.": "Service busy. Try again shortly.",
    "Operasi sistem gagal. Periksa izin dan vpn doctor.": "System error. Check permissions and run vpn doctor.",
    "Ada pemeriksaan atau perubahan VPN yang berjalan. Coba lagi.": "VPN busy. Try again shortly.",
    "Berkas WireGuard harus berupa teks UTF-8.": "Expected a UTF-8 WireGuard file.",
    "Ukuran berkas WireGuard tidak valid.": "Invalid WireGuard file size.",
    "Atur port dengan vpn proxy add sebelum menyalakan proxy.": "Set a port with vpn proxy add.",
    "Berkas harus berisi bagian Interface dan Peer.": "Missing Interface or Peer section.",
    "Konfigurasi memuat parameter WireGuard yang belum didukung.": "Unsupported WireGuard option.",
    "Endpoint harus berisi alamat server dan port WireGuard.": "Expected endpoint host and port.",
    "Port proxy harus berupa angka 1024 sampai 65535.": "Use a port from 1024 to 65535.",
    "Nama profil harus 1–11 karakter huruf kecil, angka atau tanda hubung.": "Use 1–11 lowercase letters, digits or hyphens.",
    "Unit VPN belum berhenti normal. Periksa vpn logs untuk profil terkait.": "Stop failed. Check vpn logs.",
    "Unit VPN gagal dijalankan atau dihentikan. Jalankan vpn logs untuk profil terkait.": "Service failed. Check vpn logs.",
    "Perintah atau pilihan tidak valid. Lihat vpn --help.": "Invalid command. Run vpn --help.",
    "Profil VPN tidak ditemukan. Jalankan vpn list.": "Profile not found. Run vpn list.",
    "Akses admin ditolak. Gunakan akun pemilik VPN Manager.": "Access denied. Use the owner account.",
    "Port proxy sudah tercatat untuk profil lain.": "Port in use. Run vpn proxy list.",
    "Proxy gagal dinyalakan. Periksa port lokal dan vpn logs.": "Proxy failed. Check port and logs.",
    "Kunci WireGuard sudah dipakai profil lain. Gunakan kunci berbeda.": "WireGuard key already in use.",
    "Nama profil sudah dipakai. Pilih nama lain atau gunakan vpn replace.": "Profile already exists.",
    "Berkas WireGuard tidak bisa dibaca dari akun ini.": "Cannot read WireGuard file.",
    "Tunnel atau perlindungan rute belum aktif. Jalankan vpn restart.": "Tunnel not ready. Run vpn restart.",
}


def error_text(message: str) -> str:
    """Preserve unfamiliar diagnostics rather than discarding recovery instructions."""
    if message in ERRORS:
        return ERRORS[message]
    pending = re.match(r"Pemulihan ([a-z0-9-]+) belum selesai\.", message)
    if pending:
        return f"Recovery pending. Run vpn down {pending[1]} before import or replace."
    if message.startswith("Penggantian belum dimulai."):
        return "Stop unconfirmed. Previous config saved. Check vpn logs and retry vpn down."
    if message.startswith("Berkas profil tersimpan, tetapi penutupan"):
        return "Config saved. Recovery still pending. Check storage and vpn info."
    if message.startswith("Berkas konfigurasi sebelumnya dipulihkan. "):
        return (
            "Config restored. Replacement may still be running. Check vpn logs and retry vpn down."
        )
    if message.startswith("Berkas konfigurasi sebelumnya dipulihkan, tetapi"):
        return "Config restored. Restart failed. Check vpn logs and retry vpn down."
    if message.startswith("Salinan lama masih disimpan, tetapi"):
        return "Restore failed. Backup kept. Check services and storage before retrying vpn down."
    return message
