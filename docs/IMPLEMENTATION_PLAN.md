# VPN Manager · Rencana implementasi

**Berikutnya · 2B.1 saja.** Kerjakan pratinjau tanpa perubahan sistem. Jangan memasang kode, membuka 1Browser, memutus VPN atau meminta reboot. [PRD](PRD.md) memuat syarat produk. Perintah 2B dan seterusnya masih rancangan.

## Tahap 1 · Pertahankan yang sudah bekerja

- [x] 1A–1C · Instalasi, profil WireGuard independen, proxy lokal tetap, DNS dan pemeriksaan IP.
- [x] 1D · Tes teknis terisolasi, perbaikan A1–A5 termasuk kegagalan ganda dan verifikasi shutdown vpn01 di PC.
- [x] 1E · CLI ringkas, log, JSON dan verifikasi tampilan PC.
- [x] Pengguna mencocokkan dua IP browser dan menguji putus-sambung vpn01. Kedua proxy sudah memakai versi relay yang diperbarui.

Bukti ada di [pengujian](TESTING.md) dan [audit](AUDIT_TAHAP_1.md). Jangan mengulang audit atau seluruh Tahap 1 tanpa perubahan yang terkait. Uji PC yang belum selesai digabung ke verifikasi rilis di bawah.

## Tahap 2 · Fitur inti PC

### 2A · Pemulihan sebelum mengubah rute · F09–F10

- [x] Kode dan simulasi untuk satu transaksi **berkas penanda**. Pratinjau, ID, timer 180 detik, konfirmasi, pembatalan, pemulihan darurat, konflik ID dan perubahan ID boot simulasi. [Bukti](TESTING.md#tahap-2a).
- [x] [Panduan offline](QUICK_START.md#5-pemulihan-lokal-tahap-2a) dan tes installer tanpa aktivasi boot otomatis.

Belum ada pemulihan rute, DNS atau firewall. Timer systemd dan urutan boot nyata belum teruji. Tidak ada reboot di 2A.

### 2B.1 · Pratinjau saja · F06, F09–F10, F13

- [ ] Rancang `vpn main NAMA --dry-run` dengan hasil ringkas dan JSON. Tampilkan dampak pada jalur umum, DNS, IPv6, Docker bridge, SSH, Tailscale dan proxy. Tolak profil proxy, konflik rute atau penanda, serta kondisi penting yang belum bisa dipastikan.
- [ ] Uji dengan data tiruan untuk kondisi didukung, konflik dan informasi tidak lengkap. Pastikan tidak ada penulisan, pemanggilan operasi perubahan atau cek IP eksternal. Permintaan tanpa `--dry-run` harus ditolak selama tahap ini.

**Selesai setelah tes pratinjau lulus.** Gunakan pemeriksaan yang ada dan logika yang bisa dipakai lagi di 2B.2. Tidak perlu VM, perubahan installer, menu atau transaksi nyata. Berhenti di sini jika tugas hanya 2B.1.

### 2B.2 · VPN utama dan kill switch di lingkungan terisolasi · F03, F06–F07, F09–F11

- [ ] Perluas 2A agar menyimpan dan memulihkan perubahan jaringan milik aplikasi. Uji gagal di tengah penerapan, batas waktu, konfirmasi dan kembali ke jaringan bawaan setelah konfirmasi. Bedakan pemulihan transaksi dari putus biasa. Jangan mengaktifkan apa pun lewat installer.
- [ ] Lindungi host dan Docker bridge sebelum perubahan rute. Gunakan tabel dan aturan nftables sendiri. Jaga transport profil lewat jaringan fisik, localhost, akses admin, DNS awal endpoint dan IPv6. Tampilkan status perlindungan di CLI dan JSON.
- [ ] Uji satu klien host, satu kontainer dan dua proxy CLI sesuai tabel PRD. Uji putus manual, endpoint diam, sesi lama dan baru, serta restart Docker hanya di VM uji. Jangan memakai Docker host atau layanan PC kerja untuk tes.

Jika VM belum tersedia, selesaikan kode dan tes terisolasi yang memungkinkan. Tandai bukti VM tertunda. Jangan beralih ke PC kerja sebagai pengganti VM.

### 2C · Pengecualian · F08

- [ ] Satu pengelola aturan untuk `vpn exclude add app|ip|subnet NILAI`, `list`, `enable`, `disable` dan `remove`. Validasi sebelum penerapan. Gunakan pemulihan jaringan 2B.2 untuk perubahan berisiko.
- [ ] Bagikan logika `vpn run direct APLIKASI` dengan peluncur permanen. Jalankan sebagai pengguna asal, jangan timpa peluncur bawaan. Tolak proses lama yang jalurnya tidak bisa dipastikan.
- [ ] Uji Direct untuk aplikasi, IP dan subnet saat utama hidup dan mati. Periksa DNS, pencabutan sesi lama dan tujuan yang sama lewat SOCKS5. Profil tetap terisolasi.

## Tahap 3 · Rilis PC

- [ ] F12 · Gunakan systemd untuk autostart pilihan dan pemulihan setelah gangguan. Uji putus manual, pergantian gateway dan pemulihan tanpa akses langsung yang tidak diizinkan.
- [ ] F13–F14 · Menu Gum minimum untuk status, sambung, putus dan pengecualian. Gunakan CLI yang ada. Uji izin agen terbatas, penolakan operasi pemilik dan transaksi bersamaan. Jangan membuat sistem akun baru.
- [ ] F01, F15 · Pastikan pemasangan ulang dan pencopotan aman. Perbarui panduan pakai dan pemulihan hanya untuk perubahan yang terlihat pengguna.
- [ ] Sebelum aktivasi nyata, verifikasi di VM Ubuntu terpisah yang disetujui. Buktikan timer systemd memulihkan jaringan saat CLI mati, konfirmasi sah bertahan dan pelepasan perlindungan bisa dilakukan tanpa internet. Gabungkan pengujian boot tanpa endpoint dan pemulihan transaksi terputus dalam satu skenario. Bandingkan IP host sebelum dan sesudah dua proxy aktif dengan VPN utama belum diaktifkan. Cek terminal ditutup, penggantian gagal pada profil uji dan port setelah reboot. Gabungkan uji utama, Docker, Direct, akses admin dan rollback. Gunakan kembali bukti 2A–2C yang masih berlaku.

## Tahap 4 · VPS setelah PC stabil

Semua uji dilakukan pada VPS uji terpisah yang disetujui. Jangan gunakan VPS aktif.

- [ ] Pastikan console provider atau jalur pemulihan independen bekerja. Audit SSH NAT, rute balasan, Tailscale dan layanan yang digunakan. Uji rollback kecil tanpa konfirmasi sebelum aktivasi utama.
- [ ] Pertahankan sesi awal. Sebelum konfirmasi, uji login baru melalui jalur yang dipakai seperti SSH dan XRDP privat. Uji kondisi putus dan boot pada VPS uji terpisah, bukan VPS aktif. Periksa Docker serta proxy melalui CLI. Tunda aktivasi VPS bila akses cadangan gagal.

## Pengujian manual 1Browser oleh pengguna

**Hanya pengguna** · AI tidak membuka, menjalankan, mengatur atau menguji 1Browser di PC maupun VPS. Berikan alamat proxy dan hasil CLI. Pengguna menguji browser bila perlu, tanpa menahan pekerjaan teknis lain.

- [ ] Bukti tambahan untuk klaim isolasi browser meliputi DNS, WebRTC, IPv6, UDP/QUIC, sesi saat proxy atau tunnel mati terpisah, restart, ganti lokasi dan akses port dari perangkat lain. Lihat [panduan manual](TESTING.md#pengujian-manual-1browser-oleh-pengguna).
