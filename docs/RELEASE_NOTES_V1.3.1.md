# VPN Manager v1.3.1

## Sebelum memperbarui dari v1.3.0

**Catat profil tambahan yang boleh berbagi IP.** Auto Resolve sekarang On untuk profil baru dan lama. v1.3.0 tidak menyimpan perbedaan antara Off dan belum diatur. Keduanya menjadi On. Profil dengan On tersimpan tetap On.

Setelah v1.3.1 tersedia sebagai rilis stabil, jalankan `vpn update` sebagai pemilik. Periksa `vpn --version`. Untuk profil yang boleh berbagi IP, pilih **Auto Resolve** di menu profil untuk mematikannya atau jalankan `vpn auto-resolve-duplicate-ip vpn01 off` dengan nama yang sesuai. Mulai v1.3.1, pilihan Off disimpan secara eksplisit dan bertahan pada pembaruan berikutnya.

Installer mempertahankan profil, label, lokasi, key, port, Autostart, jadwal, VPN utama, Kill Switch, Exclude dan Public Access. Pemasangan tidak mengaktifkan VPN atau memutus koneksi. Monitor berikutnya dapat menutup sesi SOCKS5 aktif selama verifikasi. Siapkan waktu yang aman untuk memperbarui.

## Jika IP belum unik

- Saat On, trafik pengguna ditahan sampai DNS, jalur SOCKS5 dan keunikan IP terverifikasi. Proxy yang sengaja dihentikan tetap mati.
- VPN utama dan profil Off dipertahankan. Di antara profil On, koneksi terlama diprioritaskan. Jika urutan tidak diketahui atau seri, nomor profil terkecil didahulukan, lalu nama.
- Saat konflik terdeteksi, sesi proxy yang kalah ditutup. Tiga percobaan pertama dilakukan segera, lalu jeda 30, 60, 120, 180 dan 300 detik. Percobaan berlanjut setiap 300 detik sampai unik atau dibatalkan dengan Off atau Disconnect.
- IP bisa berubah di antara pemeriksaan. Deteksi tidak seketika dan provider bisa memberi IP yang sama lagi. [Panduan Auto Resolve](QUICK_START.md#auto-resolve-duplicate-ip)

## Menu Gum

Buka profil untuk mengatur **Schedule** dan, pada profil tambahan, **Auto Resolve**. Pilih **Status** untuk rincian dan **Logs** untuk riwayat. Setelah aksi koneksi, fokus kembali ke Status. Saat impor, edit kolom langsung di Review & Save. Jika Save & Connect gagal menyambungkan, profil tetap tersimpan.

Konfirmasi perubahan berisiko, pratinjau, Save/Restore dan timer pemulihan tetap berlaku. Disconnect manual pada VPN utama mengembalikan jaringan bawaan. Kill Switch On melindungi saat koneksi yang masih diminta mengalami gangguan. [Contoh layar](GUM.md#navigasi-ringkas) · [Instalasi](QUICK_START.md#1-pasang-di-ubuntu-2404)

## Reconnect dan Public Access Automatic

VPN utama dapat tersambung kembali dan menjalankan restart terjadwal saat sesi Exclude App Direct aktif. VPN Manager memeriksa kepemilikan sesi dan rute lokalnya saat memvalidasi jalur balasan admin.

Siapkan bridge Docker sebelum aktivasi VPN utama. Bridge baru setelah aktivasi belum didukung. Rute balik bridge bisa terputus dan Automatic dapat menolak verifikasi saat reconnect.
