# Roadmap MVP VPN Manager di VPS Ubuntu XFCE

## Rilis v1.2.0

[Rencana Tahap 9](IMPLEMENTATION_PLAN.md#tahap-9--v120) · Satu pembaruan VPS setelah 9A, 9B dan 9C selesai, direview dan dirilis. Versi stabil sekarang v1.1.1. Pemilik mengonfirmasi update v1.1.1 tanpa merinci perangkat.

- [ ] Setelah izin pemasangan, catat versi, status profil dan akses cadangan. Pemilik memperbarui sekali melalui akun admin dan memeriksa versi, DNS, IP, SOCKS5 serta login admin baru.
- [ ] Pemilik memeriksa internet biasa → Connect → ganti lokasi → Disconnect kembali ke IP asli. Pastikan proxy tetangga tetap berjalan dan jadwal bawaan Off.
- [ ] Catat hasil di handover. Pakai bukti lab untuk gangguan, rollback, interval panjang dan boot. Tidak perlu memutus koneksi untuk simulasi gangguan atau mengulang 1Browser.

## Riwayat pemasangan

**v1.1.0** · Pemilik berhasil memasang [v1.1.0](https://github.com/milyarderpro/vpnku/releases/tag/v1.1.0) melalui `vpn update`. SHA-256 dan versi terverifikasi. VPN utama terlindungi, Automatic, 3/5 online tanpa duplikat. vpn02 dan vpn03 offline.

**Riwayat 8C** · Pemilik memasang [Tahap 8C.1–3](https://github.com/milyarderpro/vpnku/commit/56009484f6cb79baa944018b62b16c43e1649b9c) dari folder proyek melalui akun admin.

- [x] Pembaruan `1d96e7b` → `5600948` selesai. Sebelum dan sesudah, VPN utama terverifikasi, perlindungan aktif, Public Access Automatic, 4/5 profil online, DNS OK untuk profil aktif, IP aktif tetap dan tanpa duplikat. vpn03 tetap offline. Setelah pembaruan SOCKS5 aktif pada 1081, 1082 dan 1084. Port 1083 offline sesuai status vpn03.
- [ ] Pertahankan sesi awal dan cek login SSH baru lewat Tailscale.
- [x] Pemilik mencoba `vpn menu` pada `5600948` dan mengonfirmasi navigasi lebih sederhana, cepat dan nyaman sesuai harapan.

**[Beranda Tahap 7](IMPLEMENTATION_PLAN.md#tahap-7--menu-gum) terverifikasi di VPS.** Pemilik sudah membuka [menu interaktif](QUICK_START.md#menu-interaktif). Pemilih file menampilkan subfolder USA. Impor `sg-sng.conf` memakai private key dari file secara otomatis. Pemilik menyimpan `vpn03` dalam keadaan offline dengan referensi key tersendiri, lalu memilih **Connect**. Menu menampilkan Online, DNS OK dan `socks5://127.0.0.1:1083`.

**Pemakaian key bergantian** · Pemilik berhasil mengimpor profil dengan key tersimpan. Saat key masih dipakai oleh `vpn02`, menu menolak koneksi kedua dan menyebut `vpn02`. Ini sesuai [aturan pemakaian bersama](GUM.md#aturan-pemakaian-bersama).

Gunakan checklist ini untuk mengikuti pemasangan dan penggunaan di VPS. Nomor 01–11 menunjukkan urutan pekerjaan pengguna. [Plan implementasi](IMPLEMENTATION_PLAN.md) mencatat pengembangan kode dan bukti teknis.

- Centang hanya hasil yang sudah terbukti. Perbarui posisi sekarang saat melanjutkan.
- Jalankan perintah VPS dari akun `admin` melalui SSH Tailscale. Gunakan konsol provider untuk pemulihan. Jangan simpan kunci, kata sandi atau isi konfigurasi pribadi di Git.
- **Tahap 04–07 hanya untuk profil SOCKS5.** Jangan mengaktifkan VPN utama, mengubah firewall atau me-reboot VPS produksi untuk pengujian.

## 01–03. Persiapan yang sudah selesai

- [x] **01 · Pengembangan.** Kode MVP masuk ke `main` melalui PR #5 dan #6.
- [x] **02 · Pengujian otomatis.** 141 tes unit dan kedua workflow lulus. [Bukti lab](TESTING.md#tahap-3) mencakup boot, rollback dan simulasi Tailscale.
- [x] **03 · Pemeriksaan awal.** Pengguna mengonfirmasi SSH dan XRDP lewat Tailscale, login konsol provider di `/dev/tty1` dan hak sudo. Resource serta dependensi diperiksa. Akses konsol saat jaringan gagal belum diuji.

## 04. Instalasi VPN Manager

- [x] Dependensi VPS terverifikasi. `wg --version` menampilkan `wireguard-tools v1.0.20210914` dan `microsocks` ditemukan di `/usr/bin/microsocks`.

  ```bash
  sudo apt update && sudo apt install --no-install-recommends wireguard-tools microsocks
  wg --version && command -v microsocks
  ```

- [x] Repositori berhasil diambil di VPS. `main` dan `origin/main` menunjuk ke `a0670ff`. Jika folder proyek sudah ada, periksa versi dan perubahan lokal sebelum memperbarui.

  ```bash
  git clone --branch main https://github.com/milyarderpro/vpnku.git
  cd vpnku && git --no-pager log -1 --oneline
  ```

- [x] Pemilik menjalankan `bash scripts/install.sh` di VPS. Validasi sudoers lulus dan installer melaporkan VPN Manager terpasang.
- [x] `vpn doctor` mendeteksi WireGuard dan namespace jaringan tanpa laporan paket yang kurang.
- [x] `vpn list` dan `vpn status` menampilkan `No profiles`. Host memakai jaringan bawaan. IPv4 publik belum diukur.

**Selesai** bila CLI siap dan tidak ada dependensi SOCKS5 yang kurang. [Panduan instalasi](QUICK_START.md#1-pasang-di-ubuntu-2404)

## 05. Impor profil WireGuard

- [x] Konfigurasi LTM, DTW dan NYC tersedia di `~/Downloads` pada VPS.
- [x] Impor `vpn01` (US LTM), `vpn02` (US DTW) dan `vpnmain` (US NYC) berhasil.
- [x] `vpn list` mengonfirmasi port 1081 dan 1082 untuk dua profil browser. Profil utama tanpa port. Ketiganya offline.

## 06. SOCKS5 dan 1Browser

- [x] IPv4 awal host sudah diukur dengan `vpn status --host-ip` saat kedua proxy offline dan jaringan bawaan aktif. Bandingkan dengan hasil di terminal pengguna.
- [x] `vpn01` dan `vpn02` online, DNS keduanya OK. IPv4 host tetap sama dengan pengukuran awal dan `vpnmain` offline.
- [x] `vpn check --duplicates` mengonfirmasi kedua IP aktif berbeda. `vpn proxy list` menunjukkan kedua layanan aktif di port 1081 dan 1082.
- [x] Pengguna melaporkan 1Browser di VPS berhasil dibuka dan IP berubah. Kecocokan IP setiap profil dengan CLI belum dikonfirmasi.

  | Profil | Alamat proxy |
  |---|---|
  | vpn01 · US LTM | `socks5://127.0.0.1:1081` |
  | vpn02 · US DTW | `socks5://127.0.0.1:1082` |

**Dilewati atas pilihan pengguna** · Uji putus-sambung 1Browser sudah dilakukan di PC lokal menurut pengguna. Tidak perlu mengulangnya untuk lanjut ke Tahap 07. Perilaku browser saat proxy VPS putus belum terverifikasi. [Panduan manual](TESTING.md#pengujian-manual-1browser-oleh-pengguna)

## 07. Autostart dan sambung ulang

- [x] Pengguna mengaktifkan autostart untuk `vpn01` dan `vpn02`.
- [x] Status kedua profil di VPS menunjukkan `Autostart: profile` dan `Reconnect: monitoring`. CLI sudah memeriksa timer boot lewat systemd.
- [x] Gunakan [bukti lab](TESTING.md#tahap-3) untuk boot dan sambung ulang terbatas. Putus manual menghentikan percobaan pada boot ini. Tidak ada uji reboot atau gangguan paksa di VPS produksi.

Tidak perlu sengaja mengganggu jaringan produksi. [Panduan autostart](QUICK_START.md#8-autostart-dan-sambung-ulang)

## 08. Verifikasi sebelum aktivasi VPN utama

Untuk instalasi baru, berhenti sebelum Tahap 09 jika ada syarat yang belum terpenuhi. Profil SOCKS5 tetap bisa dipakai sendiri.

- [x] Pratinjau awal `vpn main vpnmain --dry-run` selesai dengan hasil `Preview blocked`. VPN Manager mendeteksi `nftables.service` aktif atau masih bisa dijalankan. Tidak ada perubahan jaringan.
- [x] Inventaris awal · `sudo nft list tables` menampilkan `filter`, `nat` dan `mangle` untuk IPv4 dan IPv6. Nama tabel saja belum menunjukkan isi aturan atau konflik iptables lama.
- [x] `iptables v1.8.10 (nf_tables)` terkonfirmasi. Pemeriksaan tabel lama tidak menampilkan `mangle`. Karena pesan galat disembunyikan, hasil kosong belum memastikan kedua berkas bisa dibaca. Pratinjau berhenti di pemeriksaan layanan sebelum memeriksa aturan.
- [x] PR #7 membuktikan mask permanen, boot dan pemulihan untuk UFW aktif maupun nonaktif. Saat inventaris awal VPS, UFW inactive, `nftables.service` loaded/inactive/disabled dan `/etc/nftables.conf` memuat `flush ruleset`. [Bukti lab](TESTING.md#firewall-ufw-pr-7)
- [x] Pratinjau baru di `9583ff9` lulus CI dengan mesh simulasi. Installer sama dengan `a0670ff`. VPS kemudian diperbarui ke `ee6dfc8` lalu `ad1c784`.
- [ ] Cek semua penghalang sebelum mengubah unit. Pastikan VPS tidak bergantung pada `nftables.service`, catat keadaan awal, dan ikuti langkah mask serta enable recovery boot dari konsol setelah syarat aktivasi dipenuhi. [Persiapan dan cara membatalkan](QUICK_START.md#persiapan-vps-dari-konsol)
- [x] Terminal XFCE melalui Remmina menunjukkan `x11 :10.0`. Format DISPLAY didukung.
- [ ] Ikuti [prosedur VPS uji terpisah](TESTING.md#verifikasi-vps-uji). Buktikan pemulihan melalui konsol independen, firewall, rollback, Tailscale nyata, sesi lama dan login baru SSH serta XRDP saat aktivasi, putus, sambung ulang dan login baru setelah boot.
- [x] Chrome native lulus di VM XFCE/XRDP. VPN Manager mengelola izin forwarding sementara pada kebijakan Docker yang mewakili VPS. [Bukti forwarding otomatis](TESTING.md#forwarding-otomatis-chrome-direct)
- [x] PR #8 selesai ditinjau dan digabung. Setelah pembaruan VPS ke `ad1c784`, VPN utama terverifikasi, perlindungan aktif, kedua SOCKS5 aktif dan ketiga profil memantau sambung ulang.
- [ ] Dapatkan persetujuan khusus pemilik untuk aktivasi produksi sesuai [PRD](PRD.md#keputusan-terpisah).

## 09. Aktivasi VPN utama

Hanya setelah Tahap 08 lulus. Jangan menyalin rangkaian aktivasi dan konfirmasi sebagai satu perintah.

- [ ] Pertahankan SSH dan XRDP awal. Siapkan konsol provider. Ulangi pratinjau dan pastikan recovery boot `ready`. Timer baru dipasang oleh `--apply` sebelum jaringan berubah.
- [ ] Pemilik menjalankan `vpn main vpnmain --apply` dan mencatat ID transaksi.
- [x] Setelah pembaruan, `vpn status --host-ip` menunjukkan perlindungan aktif, DNS lulus, IP host sama dengan VPN utama dan tiga IP profil berbeda.
- [ ] Pastikan sesi lama responsif. Buka SSH baru dan login XRDP baru melalui IP Tailscale.
- [ ] Hanya jika semua pemeriksaan lulus sebelum 180 detik, jalankan `vpn confirm ID` dengan ID transaksi yang benar.

**Jika gagal atau waktu tidak cukup**, jangan konfirmasi. Gunakan `vpn rollback ID` dari konsol atau tunggu timer. Kondisi awal dapat memakai IP asli. Setelah konfirmasi, `vpn down vpnmain` tetap memblokir trafik umum. Lihat [pemulihan tanpa internet](QUICK_START.md#9-pencopotan-dan-pemulihan-tanpa-internet).

## 10. Exclude aplikasi, IP dan subnet

Uji di VPS uji pada Tahap 08. Setelah aktivasi, terapkan hanya pengecualian yang dibutuhkan pemilik. **Direct memakai IP asli.**

- [x] Pemilik memeriksa IPv4 publik di XFCE pada `ad1c784`. Chrome Direct sekali jalan memakai IP asli VPS dan Chrome biasa memakai IP VPN utama saat keduanya terbuka. Pemeriksaan ini hanya mencakup IPv4 publik.
- [x] Pada `8c38108`, pemilik mengonfirmasi Chrome lewat Applications → Internet → Google Chrome memakai IP asli VPS. Ikon desktop lama memakai VPN utama saat itu. Hasil tersebut mendahului sinkronisasi shortcut PR #10 dan tidak membuktikan perilaku ikon pada v1.0.0.
- [ ] Gunakan [panduan Direct](QUICK_START.md#7-direct-di-vm-uji) untuk aplikasi native yang didukung, satu IP dan satu subnet yang diizinkan.
- [ ] Periksa `vpn exclude list`. Uji nonaktifkan, aktifkan dan hapus aturan memakai ID yang benar. Periksa pula sesi lama setelah pencabutan.
- [ ] Pastikan hanya tujuan yang diizinkan memakai jalur asli. Trafik lain tetap melalui VPN utama, DNS terlindungi dan kedua proxy tetap terisolasi.
- [ ] Jika muncul ID transaksi, verifikasi akses admin dan jalur trafik sebelum konfirmasi. Jika gagal, batalkan transaksi.

## 11. Penyelesaian MVP

Gunakan kembali hasil tahap sebelumnya. Catat lingkungan dan versi yang diuji. Jangan sengaja memutus akses produksi untuk mengulang tes lab.

- [ ] Sistem dan DNS melalui VPN utama. Saat tunnel putus, trafik umum terblokir.
- [ ] Catat hasil penggunaan 1Browser dan batas bukti isolasi VPS sesuai Tahap 06. Tidak perlu mengulang uji putus-sambung.
- [ ] Direct hanya berlaku sesuai izin. Autostart dan sambung ulang mengikuti pilihan pemilik.
- [ ] SSH dan XRDP melalui Tailscale tetap berfungsi. Pemulihan melalui konsol dan rollback terbukti.
- [ ] Pemilik memverifikasi hasil akhir dan mencatat batas yang tersisa.

Tunda fitur tambahan dan perbaikan kosmetik. Buka kembali langkah yang relevan hanya bila ada kegagalan fungsi inti, risiko keamanan, kehilangan data atau akses, atau bukti yang belum cukup.
