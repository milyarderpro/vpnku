# VPN Manager v1.1.0

## Yang baru sejak v1.0.0

- **Menu interaktif di SSH dan XFCE.** Buka `vpn menu` untuk mengelola koneksi, mengimpor profil, melihat alamat SOCKS5, mengatur Exclude dan memeriksa gangguan. Berpindah antarprofil terasa lebih cepat dan kembali ke pilihan terakhir.
- **Ganti lokasi tanpa membuat ulang profil.** Kamu bisa mengganti lokasi profil SOCKS5 sambil mempertahankan nama profil, port dan pilihan autostart. Private key bisa disimpan dan dipakai ulang saat impor. Profil yang berbagi satu key hanya bisa tersambung bergantian.
- **Pilihan untuk akses publik saat VPN utama aktif.** Mode Automatic menjaga jalur balasan koneksi IPv4 publik yang sudah diizinkan, seperti SSH dan desktop jarak jauh. Mode Restricted membatasi layanan dan sumbernya. Mode Disabled mematikan pengecualian ini. Upgrade dari v1.0.0 mempertahankan perilaku akses lama. Port tetap diatur oleh firewall dan penyedia VPS.

## Cara mendapatkan versi ini

Setelah v1.1.0 tersedia sebagai [rilis stabil](https://github.com/milyarderpro/vpnku/releases/latest), jalankan `vpn update` dari akun pemilik, lalu cek dengan `vpn --version`. Profil, private key, port SOCKS5, konfigurasi VPN utama, autostart dan aturan Exclude tersimpan tetap dipakai.

Untuk instalasi baru di Ubuntu 24.04, gunakan [perintah instalasi di README](../README.md#instalasi). Untuk memakai `vpn menu`, pasang [Gum 0.17 atau lebih baru](QUICK_START.md#menu-interaktif). CLI dan otomasi JSON tetap bisa dipakai tanpa Gum.
