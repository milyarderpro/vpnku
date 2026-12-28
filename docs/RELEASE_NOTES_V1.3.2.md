# VPN Manager v1.3.2

Saat monitor memeriksa IP beberapa profil, Anda dapat membuka status dan berpindah profil selama pemeriksaan berlangsung. Ini mengurangi kemunculan pesan `VPN busy`. Waktu respons layanan IP tetap memengaruhi durasi pemeriksaan.

Jika dua profil yang dilindungi memakai IP yang sama, monitor menunggu pembacaan yang sedang berjalan selesai. Monitor memeriksa ulang konfigurasi sebelum memblokir proxy yang kalah dan mencoba menyambungkannya kembali. Permintaan baru masih dapat menerima `busy` selama antrean konflik atau perubahan jaringan.

Jalankan `vpn update`, lalu periksa `vpn --version` dan `vpn list`. Pengaturan Auto Resolve yang disimpan di v1.3.1 tetap berlaku.

**Jika memperbarui dari v1.3.0 atau lebih lama**, Auto Resolve menjadi On untuk profil tanpa pilihan tersimpan. v1.3.0 tidak membedakan Off dari pilihan yang belum diatur. Jika profil boleh berbagi IP, pilih Off kembali setelah pembaruan. Monitor dapat menutup sesi SOCKS5 yang berkonflik.
