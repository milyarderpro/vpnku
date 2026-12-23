# VPN Manager · Rencana implementasi

**Target rilis** · VPS Ubuntu 24.04 dengan XFCE. PC lokal hanya untuk pengembangan. Lab Ubuntu Server sudah menguji boot, pemulihan, SSH LAN dan Docker dengan gateway privat. Gunakan kembali bukti itu sejauh sesuai dengan [kebutuhan VPS](PRD.md).

## Aktif · Cocokkan dengan VPS sebelum mengubah routing

- [x] Data pengguna · Ubuntu 24.04.5 LTS, satu rute default IPv4 statis melalui gateway LAN privat /24, systemd-networkd dan systemd-resolved aktif. NetworkManager tidak aktif. Gunakan topologi ini di lab. Dukungan gateway publik di luar cakupan VPS ini.
- [x] Layanan · SSH, XRDP, Tailscale dan Docker aktif. Bridge docker0 sudah ada dengan status linkdown. Unit UFW aktif. Unit nftables.service inactive dan disabled.
- [ ] Firewall lab · Uji penolakan nftables.service yang disabled/inactive, lalu uji UFW aktif dengan mask permanen manual. Buktikan UFW reload, boot, SSH lab dan pemulihan kondisi awal. Lihat [prosedur](QUICK_START.md#6-lihat-pratinjau-vpn-utama).
- [ ] Sebelum aktivasi VPS · Verifikasi prosedur firewall dan login baru SSH/XRDP melalui Tailscale nyata di lingkungan rilis. Siapkan konsol independen.
- [x] Konfirmasi pengguna · SSH dan Remmina ke XRDP memakai IP Tailscale. Docker hanya terpasang, belum digunakan dan tidak ada kontainer berjalan. Ini mencatat kondisi awal, pengujian akses saat VPN aktif masih terbuka.
- [ ] Pastikan jenis sesi XFCE saat desktop aktif. Hasil tty berasal dari SSH dan belum membedakan X11 dari Wayland. Pemeriksaan ini hanya diperlukan untuk Direct aplikasi.

## Syarat merge Tahap 2B.2 dan 2C

Lanjutkan di PR #5. Review atas `0cea092` menerima R1 dan R3. R2 lulus untuk rute publik tambahan yang diuji. Selesaikan hanya poin berikut dan regresi terkait.

- [ ] DNS · Jika pencarian DNS sistem melalui VPN gagal, hentikan sebelum aturan LAN dan Direct. Di VM, uji resolver LAN yang terikat ke antarmuka fisik saat tunnel turun dan tabel guard hilang. Pastikan probe berjalan dan tidak ada paket DNS keluar lewat jalur fisik.
- [ ] Gateway · Cocokkan pratinjau, aktivasi, upgrade dan boot dengan gateway VPS target. Uji gateway privat statis dan penolakan gateway publik yang belum didukung. Tolak jalur yang belum aman sebelum perubahan. Buktikan instalasi lama tetap utuh jika ditolak. Penolakan gateway target belum memenuhi syarat rilis VPS.
- [ ] Docker · Uji bridge yang muncul setelah aktivasi. Buktikan trafik umum tidak bocor saat tunnel turun. Jika hanya konektivitas yang gagal, dokumentasikan batasnya dan tunda dukungan dinamis. Pertahankan konektivitas bridge standar yang sudah ada saat aktivasi dan uji restart.
- [ ] Cocokkan tes unit, integrasi dan VM GitHub Actions dengan kandidat kode gabungan. Tinjau perubahan dan regresi terkait saja. Jika syarat merge di [PRD](PRD.md#keputusan-terpisah) terpenuhi, tutup review teknis. Merge tetap menunggu instruksi pengguna.

## Tahap 1 · Pertahankan yang sudah bekerja

- [x] 1A–1C · Instalasi, profil WireGuard independen, proxy lokal tetap, DNS dan pemeriksaan IP.
- [x] 1D · Tes teknis terisolasi, perbaikan A1–A5 termasuk kegagalan ganda dan verifikasi shutdown vpn01 di PC.
- [x] 1E · CLI ringkas, log, JSON dan verifikasi tampilan PC.
- [x] Pengguna mencocokkan dua IP browser dan menguji putus-sambung vpn01. Kedua proxy sudah memakai versi relay yang diperbarui.

Bukti ada di [pengujian](TESTING.md) dan [audit](AUDIT_TAHAP_1.md). Jangan mengulang audit atau seluruh Tahap 1 tanpa perubahan yang terkait. Pertahankan hasil PC sebagai bukti pengembangan saja.

## Tahap 2 · Fitur inti VPN

### 2A · Pemulihan sebelum mengubah rute · F09–F10

- [x] Kode dan simulasi untuk satu transaksi **berkas penanda**. Pratinjau, ID, timer 180 detik, konfirmasi, pembatalan, pemulihan darurat, konflik ID dan perubahan ID boot simulasi. [Bukti](TESTING.md#tahap-2a).
- [x] [Panduan offline](QUICK_START.md#5-pemulihan-lokal-tahap-2a) dan tes installer tanpa aktivasi boot otomatis.

Tahap 2A hanya menguji penanda. Pengujian timer jaringan dan boot nyata ada di [lab VM 2B.2](TESTING.md#vm-ubuntu-server-2404).

### 2B.1 · Pratinjau saja · F06, F09–F10, F13

- [x] `vpn main NAMA --dry-run` menampilkan dampak pada jalur umum, DNS, IPv6, Docker bridge, SSH, Tailscale, dan proxy dalam teks dan JSON. Profil proxy, konflik rute atau penanda, dan kondisi penting yang belum bisa dipastikan ditolak.
- [x] Tes data tiruan mencakup kondisi didukung, konflik, informasi tidak lengkap, dan penolakan tanpa `--dry-run`. Tes memastikan pratinjau berjalan tanpa penulisan, pemanggilan operasi perubahan, atau cek IP eksternal. [Bukti](TESTING.md#tahap-2b1)

[Panduan pratinjau](QUICK_START.md#6-lihat-pratinjau-vpn-utama). Pengujian jaringan di VM masuk cakupan 2B.2.

### 2B.2 · VPN utama dan kill switch di lingkungan terisolasi · F03, F06–F07, F09–F11

- [x] Gunakan jurnal, ID, dan timer 2A untuk transaksi VPN utama. Tes mock mencakup gagal di tengah aktivasi, batas waktu, konfirmasi, dan percobaan ulang pemulihan. Uji kernel membuktikan rollback dan pelepasan setelah konfirmasi mengembalikan rute, DNS lab, dan firewall awal.
- [x] Pasang guard nftables milik aplikasi sebelum rute. Uji hostname, blokir IPv6 luar, jalur host dan bridge, dua proxy independen, putus manual, pemulihan, peer diam, serta sesi lama dan baru. Rute Tailscale mesh diuji dengan antarmuka tiruan. Status perlindungan tampil terpisah di CLI dan JSON. [Bukti](TESTING.md#tahap-2b2)
- [x] Audit 2B.2 · Hapus isolasi darurat, ukur IP host secara mandiri dan bandingkan aturan nftables dengan kebijakan yang diharapkan. Regresi unit dan simulasi migrasi lulus. [Bukti](TESTING.md#perbaikan-audit-2b2)
- [x] Uji ulang kernel dan installer setelah audit. [Bukti GitHub Actions](TESTING.md#perbaikan-audit-2b2).
- [x] Di VM Ubuntu Server, picu kegagalan guard saat boot. Console serial tetap bisa dipakai, trafik uji host dan kontainer terblokir. Pulihkan konfigurasi dari console dan periksa boot berikutnya.
- [x] Buktikan guard aktif sebelum systemd-networkd, timer systemd berjalan sendiri setelah CLI ditutup, DNS systemd-resolved, login SSH baru di LAN lab, kontainer dan restart Docker. [Bukti VM](TESTING.md#vm-ubuntu-server-2404).
- [x] Perbaikan final F1–F3 · Regresi mock untuk status, kompatibilitas nftables dan pelepasan guard lulus.
- Cocokkan hasil pemulihan guard dan restart Docker dengan commit terbaru di Checks PR #5. [Bukti audit final](TESTING.md#audit-final-2b2-dan-2c)
- Tindak lanjut review R1–R3 mencakup keamanan upgrade, rute publik spesifik, dan probe Docker sebelum SSH. [Cakupan dan bukti](TESTING.md#tindak-lanjut-review-independen)

### 2C · Pengecualian · F08

- [x] Kode dan tes unit untuk satu pengelola aturan untuk `vpn exclude add app|ip|subnet NILAI`, `list`, `enable`, `disable` dan `remove`. Validasi sebelum penerapan. Gunakan pemulihan jaringan 2B.2 untuk perubahan berisiko.
- [x] Kode dan tes mock berbagi logika `vpn run direct APLIKASI` dengan peluncur permanen `vpn exclude launch ID`. Jalankan sebagai pengguna asal, jangan timpa peluncur bawaan. Tolak proses lama yang jalurnya tidak bisa dipastikan.
- [x] 116 tes unit lulus setelah perbaikan audit 2B.2–2C. Cakupan tambahan meliputi rollback serentak, status IP host, SSH di LAN, konflik pratinjau dan pemeriksaan koneksi aplikasi. [Hasil dan batas bukti](TESTING.md#tahap-2c).
- [x] Lab kernel menguji namespace aplikasi, IP dan subnet, DNS, pencabutan sesi dan dua SOCKS5. Peluncuran aplikasi desktop disimulasikan.
- [x] VM Ubuntu Server menguji SSH saat subnet Direct mencakup LAN dan pemeriksaan DNS serta HTTPS aplikasi saat Docker memblokir atau mengizinkan jalur. Proses grafis diganti dengan `sleep`.

## Tahap 3 · Rilis MVP VPS Ubuntu XFCE

Gunakan lab GitHub Actions dan VPS uji terpisah yang disetujui untuk hal yang belum terbukti. Jangan menguji di PC kerja atau VPS aktif.

- [ ] F09–F10 · Pastikan konsol pemulihan independen bekerja. Uji rollback otomatis setelah CLI ditutup dan saat reboot di tengah transaksi. Pastikan konfirmasi bertahan dan perlindungan bisa dilepas tanpa internet.
- [ ] F06–F10 · Di VPS uji dengan Tailscale nyata, pertahankan sesi SSH dan XRDP saat aktivasi, tunnel putus dan sambung ulang. Uji login SSH baru serta login XRDP baru lewat IP Tailscale pada tiap kondisi dan setelah boot. Simulasi mesh dan SSH LAN belum membuktikan akses ini. Pastikan konsol pemulihan tidak bergantung pada Tailscale. Jangan membuka port publik.
- [ ] F03–F08 · Buktikan dua SOCKS5 tetap terisolasi, sistem dan DNS mengikuti VPN, serta Direct aplikasi, IP dan subnet bekerja. Peluncur saat ini memerlukan `wayland-0`. Sesuaikan bila diperlukan dan uji aplikasi native dalam sesi XFCE target tanpa melibatkan 1Browser.
- [ ] F12 · Uji autostart pilihan dan pemulihan setelah gangguan. Putus manual tidak memicu sambung ulang. Pastikan perlindungan tetap berlaku saat boot tanpa endpoint.
- [ ] F01, F13–F15 · Pertahankan CLI ringkas dan JSON versi 1. Uji izin agen terbatas, transaksi bersamaan, pemasangan ulang dan pencopotan aman. Perbarui panduan pemulihan sesuai hasil uji.
- [ ] Sebelum aktivasi produksi, penuhi [syarat aktivasi VPS](PRD.md#keputusan-terpisah). Jangan jadikan VPS produksi tempat mencoba perubahan.

**Backlog setelah MVP VPS** · Menu Gum, topologi tambahan, konektivitas bridge baru dan fitur Tailscale di luar kebutuhan admin. Pertahankan perlindungan trafik meski fitur ditunda.

## Pengujian manual 1Browser oleh pengguna

**Hanya pengguna** · AI tidak membuka, menjalankan, mengatur atau menguji 1Browser di PC maupun VPS. Berikan alamat proxy dan hasil CLI. Pengguna menguji browser bila perlu, tanpa menahan pekerjaan teknis lain.

- [ ] Bukti tambahan untuk klaim isolasi browser meliputi DNS, WebRTC, IPv6, UDP/QUIC, sesi saat proxy atau tunnel mati terpisah, restart, ganti lokasi dan akses port dari perangkat lain. Lihat [panduan manual](TESTING.md#pengujian-manual-1browser-oleh-pengguna).
