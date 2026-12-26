# VPN Manager v1.2.0

## Yang baru sejak v1.1.1

- **Disconnect VPN utama mengembalikan internet biasa.** `vpn down PROFIL` atau **Disconnect · use original IP** mengembalikan rute dan DNS bawaan sehingga IP asli bisa terlihat. Lokasi, key dan pilihan Kill Switch tetap tersimpan. Gunakan **Connect** atau `vpn up PROFIL` untuk tersambung lagi.
- **Kill Switch opsional.** Saat VPN utama yang masih diminta putus karena gangguan, On memblokir trafik umum selama pemulihan. Off mengizinkan jaringan bawaan. Restart terencana dan penggantian lokasi atau key memakai perlindungan selama pergantian. [Kendali VPN utama](QUICK_START.md#kendali-vpn-utama)
- **Pemulihan otomatis berlanjut.** Profil yang masih diminta aktif terus dicoba dengan jeda bertahap. SOCKS5 yang gagal dapat dipulihkan tanpa memutus tunnel sehat. Status menunjukkan percobaan berikutnya dan alasan kegagalan. [Autostart dan sambung ulang](QUICK_START.md#8-autostart-dan-sambung-ulang)
- **Scheduled Reconnect per profil.** Bawaan Off, termasuk setelah upgrade dari v1.1.1. Pilih 30 menit, 1, 3, 6, 12 atau 24 jam, atau interval khusus. Jadwal tersimpan setelah reboot dan menunggu profil tersambung. Disconnect menjedanya. Restart bisa memutus sesi aktif. Lihat IP sebelum dan sesudah saat terverifikasi. IP yang sama tetap berarti berhasil. [Pengaturan jadwal](QUICK_START.md#scheduled-reconnect)

## Instalasi dan pembaruan

Saat v1.2.0 tersedia di [rilis stabil](https://github.com/milyarderpro/vpnku/releases/latest), jalankan `vpn update` dari akun pemilik, lalu periksa `vpn --version`. Profil, private key, port SOCKS5, Autostart, VPN utama, Exclude dan Public Access tetap memakai pengaturan tersimpan.

Untuk instalasi baru gunakan [perintah instalasi di README](../README.md#instalasi). Simple Installer menyiapkan Gum jika diperlukan pada Ubuntu 24.04 amd64 dan arm64. [Panduan menu](QUICK_START.md#menu-interaktif)
