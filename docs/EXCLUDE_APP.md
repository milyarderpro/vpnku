# Exclude App di Ubuntu XFCE

Aturan Exclude App membuat aplikasi terpilih memakai jalur IPv4 asli VPS saat dibuka dari menu XFCE atau salinan launcher yang cocok. Aplikasi memakai profil bawaan dari akun pemilik. Aplikasi lain mengikuti VPN utama dan aturan yang sudah ada. [Kriteria F08](PRD.md#penerimaan-exclude-app)

## Pilih aplikasi

Jalankan dari akun pemilik VPN Manager di XFCE. Perlindungan utama harus sudah dikonfigurasi. Direct tetap bisa bekerja saat tunnel utama sedang putus.

```sh
vpn exclude apps
vpn exclude add app ID_DESKTOP
vpn exclude list
```

Salin ID berakhiran `.desktop` dari daftar. Tutup proses aplikasi yang masih berjalan, lalu buka lagi dari menu XFCE. Menu tetap memakai nama dan ikon sebelumnya. Setiap aplikasi terpilih dapat punya sesi Direct sendiri. Aturannya tersimpan dan sesi dibuat lagi saat aplikasi dibuka.

Sebelum membuka aplikasi, VPN Manager memeriksa DNS dan HTTPS melalui jalur Direct. Layanan pengecekan IP melihat IP asli VPS. Setelah pembaruan disetujui, contoh pemeriksaan singkat adalah membuka Chrome dari ikon menu biasa dan memeriksa IP publik.

## Kelola aturan

```sh
vpn exclude disable ID_ATURAN
vpn exclude enable ID_ATURAN
vpn exclude remove ID_ATURAN
```

Gunakan nomor dari `vpn exclude list`. Menonaktifkan atau menghapus aturan memutus jalur Direct dan menutup sesi aplikasi terkait. Simpan pekerjaan di aplikasi sebelum mencabut aturan. Setelah dinonaktifkan, buka lagi dari menu untuk mengikuti VPN utama. Aturan lama seperti `vpn exclude add app chrome` tetap memakai mode peluncur lama dengan profil sementara. Mode sekali jalan tersedia lewat `vpn run direct chrome`.

## Jalur peluncuran yang tersedia

- Aturan mengelola entri sistem di `/usr/share/applications` atau `/usr/local/share/applications` yang meluncurkan executable secara langsung. Admin memeriksa perintah dan argumen dari entri itu sebelum membuka Direct. Saat aturan aktif, VPN Manager mencocokkan perintah dan argumen lengkap dengan satu entri kelolaan. Nama berkas boleh berbeda. Salinan biasa milik pengguna di Desktop XDG dan di `xfce4/panel/launcher-*` memakai jalur yang sama. Nama, ikon, argumen dan izin eksekusi dipertahankan. Aksi tambahan menu klik kanan disembunyikan selama aktif agar tidak membuka jalur lain.
- Pemantau berjalan sebagai pengguna dan dimulai lagi saat masuk XFCE. Pemantau memeriksa perubahan setiap detik. Salinan baru yang langsung diklik sebelum sinkronisasi masih bisa memakai VPN utama. Saat ragu gunakan menu. Disable dan remove melepas awalan perintah pada salinan yang masih ada di lokasi tersebut. Perubahan ikon atau penggantian perintah oleh pengguna dipertahankan.
- Saat memperbarui VPN Manager, installer menyinkronkan salinan dari entri menu kelolaan yang masih utuh di lokasi standar. Aturan tersimpan tidak ditulis ulang. Pemantau tidak memulai koneksi Direct.
- Perintah kustom, kecocokan ganda, tautan simbolik, berkas dengan beberapa hard link, launcher yang dipindah keluar, autostart aplikasi, terminal dan taskbar yang mengaktifkan jendela lama bisa melewati pengelolaan. Tutup semua proses aplikasi sebelum membuka ulang. Status Enabled hanya menunjukkan aturan tersimpan.
- Daftar menandai entri yang bergantung pada D-Bus, terminal, peluncur perantara seperti Snap atau Flatpak, dan entri yang sudah ditimpa pengguna. Entri asli milik pengguna dipertahankan. Aplikasi yang memerlukan layanan D-Bus sesi seperti keyring dapat kehilangan fungsi tersebut saat dibuka lewat Direct. Dukungan aplikasi di luar jalur ini masih terbuka pada F08.
- Direct memerlukan IPv4 forwarding yang sudah tersedia serta DNS fisik IPv4 yang bisa diperiksa. Firewall lain tetap dapat memblokir. Jika pemeriksaan atau pembukaan proses gagal, Direct gagal tanpa membuka aplikasi lewat jalur cadangan. Jika aplikasi sudah berjalan di luar Direct, tutup aplikasinya dulu sebelum membuka kembali lewat menu.
- Setelah paket aplikasi mengubah perintah pada entri menunya, jalankan `vpn exclude enable ID_ATURAN` untuk memperbarui entri kelolaan. Pencopotan ditolak jika aturan desktop masih aktif atau masih ada launcher VPN Manager. Jalankan `vpn exclude disable ID_ATURAN` dari sesi desktop yang membuat launcher itu.

[Prosedur pengujian](TESTING.md) · [Checklist Tahap 4](IMPLEMENTATION_PLAN.md#tahap-4--exclude-app)
