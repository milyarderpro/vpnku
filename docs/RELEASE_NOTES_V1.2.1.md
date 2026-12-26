# VPN Manager v1.2.1 · Kandidat

- Setelah Disconnect manual, `vpn status --host-ip` menampilkan **Default network**, IPv4 asli jika berhasil diperiksa, dan profil utama **Offline**. Kill Switch dan Public Access tetap sesuai pengaturan. CLI dan Gum menampilkan **Blocked** saat perlindungan aktif dan tunnel putus. Jika perlindungan belum terverifikasi, tampil **Unverified**. JSON v1 tetap memakai `inactive`, `blocked`, `unknown` dan `healthy`.
- Saat ada perubahan VPN lain, installer memberi tahu lalu menunggu hingga 30 detik. Jika tetap sibuk, installer keluar dengan kode 4 sebelum mengganti berkas aplikasi. Coba lagi setelah proses selesai. Pemeriksaan pemulihan tetap berlaku.

Tidak ada perubahan rute, DNS, firewall atau format konfigurasi. Tunggu rilis stabil sebelum memakai `vpn update` untuk mengambil versi ini.
