# Exclude App di Ubuntu XFCE

**Target** · Pilih aplikasi terinstal sekali, buka seperti biasa, gunakan IP asli. Profil bawaan dan data tetap tersedia. Aplikasi lain mengikuti aturan jaringan yang sudah ada. [Kriteria F08](PRD.md#penerimaan-exclude-app) dan [dua langkah pengerjaan](IMPLEMENTATION_PLAN.md#tahap-4--exclude-app).

## Catatan kode versi ad1c784

- [direct.py](../src/vpn_manager/linux/direct.py) membatasi empat nama dan membuat profil sementara. Untuk aturan umum, gunakan identitas aplikasi terinstal dan peluncuran normal milik pengguna. Pertahankan mode sekali jalan yang lama.
- [exclusions.py](../src/vpn_manager/services/exclusions.py) sudah mengelola aturan. Gunakan kembali CLI dan ID yang ada. Integrasi desktop harus bisa dibatalkan tanpa menimpa berkas asli. Jangan menyatakan Direct aktif bila klik diteruskan ke proses lama atau lewat jalur yang tidak dikelola.
- [main_guard.py](../src/vpn_manager/linux/main_guard.py) dan Direct saat ini hanya menampung satu sesi. Pisahkan izin jaringan dan pembersihan tiap sesi agar mencabut satu aplikasi tidak mengganggu yang lain. Pertahankan perlindungan DNS, IPv6, Docker, SOCKS5 dan akses admin.
- [admin.py](../src/vpn_manager/admin.py) harus tetap membatasi tindakan admin. Jalankan aplikasi sebagai pemilik. Jangan menjalankan isi entri desktop sebagai root, membaca kredensial, menonaktifkan sandbox atau membuka firewall global.

Chrome hanya contoh untuk cek IP. Gunakan data tiruan untuk variasi entri aplikasi. Jangan menambah daftar pengujian pengguna. Hasil satu contoh tidak membuktikan kompatibilitas universal.

## Referensi desain

- [Desktop Entry](https://specifications.freedesktop.org/desktop-entry/latest-single/) dan [XDG Base Directory](https://specifications.freedesktop.org/basedir/latest/) menjelaskan ID, urutan pencarian, Exec dan aktivasi D-Bus. [XFCE Panel](https://docs.xfce.org/xfce/xfce4-panel/launcher) memiliki daftar peluncur sendiri.
- [Network namespaces](https://man7.org/linux/man-pages/man7/network_namespaces.7.html) menjelaskan pemisahan jaringan. [cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) menjelaskan pewarisan kelompok saat proses dibuat.
- [Penyimpanan sandi Chromium](https://chromium.googlesource.com/chromium/src/+/main/docs/linux/password_storage.md) dan [izin Flatpak](https://docs.flatpak.org/en/latest/sandbox-permissions.html) memberi contoh ketergantungan pada desktop dan sandbox.
