# VPN Manager · Rencana implementasi

**Tahap 2A · Kode dan simulasi selesai.** Pengembangan 2B hanya di lingkungan terisolasi. PC kerja tetap memakai versi yang sudah berjalan. Jangan aktifkan VPN utama di PC pengguna. [PRD](PRD.md) memuat syarat produk. Perintah mulai 2A masih rancangan.

## Tahap 1 · Pertahankan yang sudah bekerja

- [x] 1A–1C · Instalasi, profil WireGuard independen, proxy lokal tetap, DNS dan pemeriksaan IP.
- [x] 1D · Tes teknis terisolasi, perbaikan A1–A5 termasuk kegagalan ganda dan verifikasi shutdown vpn01 di PC.
- [x] 1E · CLI ringkas, log, JSON dan verifikasi tampilan PC.
- [x] Pengguna mencocokkan dua IP browser dan menguji putus-sambung vpn01. Kedua proxy sudah memakai versi relay yang diperbarui.

Bukti ada di [pengujian](TESTING.md) dan [audit](AUDIT_TAHAP_1.md). Jangan mengulang audit atau seluruh Tahap 1 tanpa perubahan yang terkait. Uji PC yang belum selesai digabung ke verifikasi rilis di bawah.

## Tahap 2 · Fitur inti PC

### 2A · Pemulihan sebelum mengubah rute · F09–F10

- [x] Buat satu transaksi pemilik dengan pratinjau, ID, kondisi awal yang tahan reboot dan daftar perubahan milik aplikasi. Pasang timer systemd independen, bawaan 180 detik. Tolak perubahan bila timer gagal atau transaksi lain aktif.
- [x] Sediakan `vpn confirm ID`, `vpn rollback ID` dan pemulihan darurat lokal dengan peringatan IP asli. Tolak ID usang. Pastikan timer dan konfirmasi tidak bisa menyelesaikan transaksi dua kali. Pulihkan transaksi terputus sebelum akses umum saat boot.
- [x] Uji simulasi dengan berkas penanda terisolasi, termasuk kegagalan timer, konflik ID dan pemulihan setelah perubahan ID boot. [Bukti dan langkah uji](TESTING.md#tahap-2a).
- [x] Sediakan [panduan pemulihan offline](QUICK_START.md#5-pemulihan-lokal-tahap-2a). Instalasi biasa tidak mengaktifkan layanan boot baru.

**Batas 2A** · Simulasi berkas penanda cukup untuk melanjutkan pengembangan terisolasi. Tidak ada tes reboot di tahap ini. Pemulihan jaringan nyata belum terbukti.

### 2B · VPN utama dan kill switch · F03, F06–F07, F09–F11

**Pengembangan terisolasi saja.** Jangan mengaktifkan VPN utama atau memasang perubahan di PC kerja. Sebelum penerapan nyata, buktikan bahwa timer systemd memulihkan perubahan saat CLI mati dan konfirmasi sah bertahan. Uji di VM yang disetujui.

- [ ] Gunakan transaksi 2A untuk `vpn main NAMA --dry-run` dan aktivasi dengan batas waktu. Periksa konflik rute, penanda, Docker, SSH dan Tailscale. Lindungi host serta trafik Docker sebelum mengganti rute. Gunakan tabel dan aturan nftables milik aplikasi.
- [ ] Pisahkan transport WireGuard lewat jaringan fisik. Jaga localhost dan jalur admin yang digunakan. Tangani resolusi awal endpoint, DNS, IPv6 dan perlindungan sejak boot. Tampilkan status perlindungan di CLI dan JSON.
- [ ] Uji tabel kondisi di PRD dalam satu rangkaian. Pakai satu klien host, satu kontainer bridge dan dua proxy CLI. Uji putus manual, endpoint diam, koneksi lama dan baru, restart Docker di lingkungan uji. Verifikasi tidak ada trafik langsung yang tidak diizinkan.

### 2C · Pengecualian · F08

- [ ] Satu pengelola aturan untuk `vpn exclude add app|ip|subnet NILAI`, `list`, `enable`, `disable` dan `remove`. Validasi sebelum penerapan. Gunakan pemulihan 2A untuk perubahan berisiko.
- [ ] Bagikan logika `vpn run direct APLIKASI` dengan peluncur permanen. Jalankan sebagai pengguna asal, jangan timpa peluncur bawaan. Tolak proses lama yang jalurnya tidak bisa dipastikan.
- [ ] Uji Direct untuk aplikasi, IP dan subnet saat utama hidup dan mati. Periksa DNS, pencabutan sesi lama dan tujuan yang sama lewat SOCKS5. Profil tetap terisolasi.

## Tahap 3 · Rilis PC

- [ ] F12 · Gunakan systemd untuk autostart pilihan dan pemulihan setelah gangguan. Uji putus manual, pergantian gateway dan pemulihan tanpa akses langsung yang tidak diizinkan.
- [ ] F13–F14 · Menu Gum minimum untuk status, sambung, putus dan pengecualian. Gunakan CLI yang ada. Uji izin agen terbatas, penolakan operasi pemilik dan transaksi bersamaan. Jangan membuat sistem akun baru.
- [ ] F01, F15 · Pastikan pemasangan ulang dan pencopotan aman. Perbarui panduan pakai dan pemulihan hanya untuk perubahan yang terlihat pengguna.
- [ ] Verifikasi rilis PC di VM Ubuntu terpisah setelah fitur siap. Gabungkan pengujian boot tanpa endpoint dan pemulihan transaksi terputus dalam satu skenario. Bandingkan IP host sebelum dan sesudah dua proxy aktif. Cek terminal ditutup, penggantian gagal pada profil uji dan port setelah reboot. Gabungkan uji utama, Docker, Direct, akses admin dan rollback. Gunakan kembali bukti 2A–2C yang masih berlaku.

## Tahap 4 · VPS setelah PC stabil

- [ ] Pastikan console provider atau jalur pemulihan independen bekerja. Audit SSH NAT, rute balasan, Tailscale dan layanan yang digunakan. Uji rollback kecil tanpa konfirmasi sebelum aktivasi utama.
- [ ] Pertahankan sesi awal. Sebelum konfirmasi, uji login baru melalui jalur yang dipakai seperti SSH dan XRDP privat. Uji kondisi putus dan boot pada VPS uji terpisah, bukan VPS aktif. Periksa Docker serta proxy melalui CLI. Tunda aktivasi VPS bila akses cadangan gagal.

## Pengujian manual 1Browser oleh pengguna

**Hanya pengguna** · AI tidak membuka, menjalankan, mengatur atau menguji 1Browser di PC maupun VPS. Berikan alamat proxy dan hasil CLI. Pengguna menguji browser bila perlu, tanpa menahan pekerjaan teknis lain.

- [ ] Bukti tambahan untuk klaim isolasi browser meliputi DNS, WebRTC, IPv6, UDP/QUIC, sesi saat proxy atau tunnel mati terpisah, restart, ganti lokasi dan akses port dari perangkat lain. Lihat [panduan manual](TESTING.md#pengujian-manual-1browser-oleh-pengguna).
