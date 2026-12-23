# Roadmap MVP VPN Manager di VPS Ubuntu XFCE

**Posisi sekarang · Tahap 05, 1 dari 3 langkah selesai.** Dua profil browser sudah diimpor. Lanjutkan dengan [profil utama](#05-impor-profil-wireguard) tanpa mengulang impor browser.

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

- [x] Empat berkas tersedia di `~/Downloads` pada VPS (LTM, DTW, BNA, CHI).
- [ ] Selesaikan impor tiga profil. `vpn01` (US LTM, 1081) dan `vpn02` (US DTW, 1082) berhasil. BNA ditolak karena kunci sudah dipakai. Coba CHI sebagai alternatif untuk `vpnmain` tanpa port. Jika ditolak juga, siapkan konfigurasi dengan kunci baru. Pengujian kedua proxy bisa berjalan sambil menunggu.

  ```bash
  vpn import ~/Downloads/us-chi.conf vpnmain --label "US CHI"
  vpn list
  ```

- [ ] Pastikan `vpn list` menunjukkan tiga profil dan port sesuai. Lokasi `vpnmain` mengikuti pilihan pemilik. Biarkan profil ini mati.

## 06. SOCKS5 dan 1Browser

- [ ] Catat IPv4 host dari `vpn status --host-ip` sebelum menyalakan proxy.
- [ ] Jalankan `vpn up vpn01` dan `vpn up vpn02`. Bandingkan kembali `vpn status --host-ip`. Pastikan IP host tetap, DNS kedua profil lulus, serta IP tunnel dan proxy masing-masing cocok.
- [ ] Periksa `vpn check --duplicates` dan `vpn proxy list`. Kedua IP harus terverifikasi dan berbeda.
- [ ] Pengguna memasang proxy di dua profil 1Browser pada VPS dan mencocokkan IP di browser dengan hasil CLI.

  | Profil | Alamat proxy |
  |---|---|
  | vpn01 · US LTM | `socks5://127.0.0.1:1081` |
  | vpn02 · US DTW | `socks5://127.0.0.1:1082` |

- [ ] Saat profil uji tidak dipakai untuk pekerjaan lain, pengguna menjalankan `vpn down vpn01`. Pastikan profil browser pertama gagal terhubung tanpa beralih ke IP asli dan profil kedua tetap berfungsi. Pulihkan dengan `vpn up vpn01`.

**Selesai** bila kedua profil bisa dipakai secara independen. Hanya pengguna menguji 1Browser. Ikuti [uji manual](TESTING.md#pengujian-manual-1browser-oleh-pengguna) sebelum menyimpulkan seluruh trafik browser terisolasi.

## 07. Autostart dan sambung ulang

- [ ] Aktifkan hanya profil yang dipilih, misalnya `vpn autostart vpn01 on`. Ulangi untuk `vpn02` bila diinginkan.
- [ ] Periksa `vpn autostart vpn01 status --json`. Pastikan `autostart_armed` sesuai pilihan.
- [ ] Cocokkan perilaku dengan [bukti lab](TESTING.md#tahap-3). Gangguan memicu percobaan terbatas. Putus manual menghentikan percobaan pada boot ini. Gunakan `vpn autostart vpn01 off` jika profil juga harus tetap mati pada boot berikutnya.

Tidak perlu sengaja mengganggu jaringan produksi. [Panduan autostart](QUICK_START.md#8-autostart-dan-sambung-ulang)

## 08. Verifikasi sebelum aktivasi VPN utama

**Berhenti sebelum Tahap 09 jika ada syarat yang belum terpenuhi.** Profil SOCKS5 tetap bisa dipakai sendiri.

- [ ] Jalankan `vpn main vpnmain --dry-run`. Kondisi VPS terakhir, `nftables.service` disabled/inactive, masih ditolak. Jangan mengubah UFW atau melakukan mask otomatis. Ikuti [panduan firewall](QUICK_START.md#6-lihat-pratinjau-vpn-utama) di lingkungan uji.
- [ ] Dari terminal XFCE melalui Remmina, cek `echo "$XDG_SESSION_TYPE $DISPLAY"`. Catat jenis sesi untuk Direct.
- [ ] Ikuti [prosedur VPS uji terpisah](TESTING.md#verifikasi-vps-uji). Buktikan pemulihan melalui konsol independen, firewall, rollback, Tailscale nyata, sesi lama dan login baru SSH serta XRDP saat aktivasi, putus, sambung ulang dan login baru setelah boot.
- [ ] Uji Direct sesuai Tahap 10 di VPS uji sebelum rilis. Pastikan topologi dan pratinjau target sesuai kondisi yang sudah diuji.
- [ ] Dapatkan persetujuan khusus pemilik untuk aktivasi produksi sesuai [PRD](PRD.md#keputusan-terpisah).

## 09. Aktivasi VPN utama

Hanya setelah Tahap 08 lulus. Jangan menyalin rangkaian aktivasi dan konfirmasi sebagai satu perintah.

- [ ] Pertahankan SSH dan XRDP awal. Siapkan konsol provider dan panduan pemulihan. Ulangi pratinjau dan pastikan perlindungan boot serta timer siap.
- [ ] Pemilik menjalankan `vpn main vpnmain --apply` dan mencatat ID transaksi.
- [ ] Periksa `vpn status --host-ip`. Pastikan perlindungan aktif, DNS lulus, IP host terverifikasi cocok dengan VPN utama dan dua SOCKS5 tetap independen.
- [ ] Pastikan sesi lama responsif. Buka SSH baru dan login XRDP baru melalui IP Tailscale.
- [ ] Hanya jika semua pemeriksaan lulus sebelum 180 detik, jalankan `vpn confirm ID` dengan ID transaksi yang benar.

**Jika gagal atau waktu tidak cukup**, jangan konfirmasi. Gunakan `vpn rollback ID` dari konsol atau tunggu timer. Kondisi awal dapat memakai IP asli. Setelah konfirmasi, `vpn down vpnmain` tetap memblokir trafik umum. Lihat [pemulihan tanpa internet](QUICK_START.md#9-pencopotan-dan-pemulihan-tanpa-internet).

## 10. Exclude aplikasi, IP dan subnet

Uji di VPS uji pada Tahap 08. Setelah aktivasi, terapkan hanya pengecualian yang dibutuhkan pemilik. **Direct memakai IP asli.**

- [ ] Gunakan [panduan Direct](QUICK_START.md#7-direct-di-vm-uji) untuk aplikasi native yang didukung, satu IP dan satu subnet yang diizinkan.
- [ ] Periksa `vpn exclude list`. Uji nonaktifkan, aktifkan dan hapus aturan memakai ID yang benar. Periksa pula sesi lama setelah pencabutan.
- [ ] Pastikan hanya tujuan yang diizinkan memakai jalur asli. Trafik lain tetap melalui VPN utama, DNS terlindungi dan kedua proxy tetap terisolasi.
- [ ] Jika muncul ID transaksi, verifikasi akses admin dan jalur trafik sebelum konfirmasi. Jika gagal, batalkan transaksi.

## 11. Penyelesaian MVP

Gunakan kembali hasil tahap sebelumnya. Catat lingkungan dan versi yang diuji. Jangan sengaja memutus akses produksi untuk mengulang tes lab.

- [ ] Sistem dan DNS melalui VPN utama. Saat tunnel putus, trafik umum terblokir.
- [ ] Dua profil 1Browser memakai IP VPN masing-masing. Putus satu profil tidak mengganggu profil lain.
- [ ] Direct hanya berlaku sesuai izin. Autostart dan sambung ulang mengikuti pilihan pemilik.
- [ ] SSH dan XRDP melalui Tailscale tetap berfungsi. Pemulihan melalui konsol dan rollback terbukti.
- [ ] Pemilik memverifikasi hasil akhir dan mencatat batas yang tersisa.

Tunda fitur tambahan dan perbaikan kosmetik. Buka kembali langkah yang relevan hanya bila ada kegagalan fungsi inti, risiko keamanan, kehilangan data atau akses, atau bukti yang belum cukup.
