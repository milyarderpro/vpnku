# VPN Manager · Rencana implementasi

**Target rilis** · VPS Ubuntu 24.04 dengan XFCE. PC lokal hanya untuk pengembangan. Lab Ubuntu Server sudah menguji boot, pemulihan, SSH LAN dan Docker dengan gateway privat. Gunakan kembali bukti itu sejauh sesuai dengan [kebutuhan VPS](PRD.md).

## Tahap 4 · Exclude App

**Aktif · Mulai dari 4A saja.** [PRD F08](PRD.md#penerimaan-exclude-app) · [Evaluasi dan kriteria uji](EXCLUDE_APP.md). VPS sudah memakai `ad1c784`. VPN utama aktif. Pertahankan hasil sebelumnya. Tahap ini tidak memerlukan perubahan VPS.

- [x] Evaluasi desain lama, kebutuhan profil asli, pilihan arsitektur dan batas bukti Chrome di VPS.
- [ ] **4A · Buktikan cara buka dan login di lab.** Pakai VM XFCE/XRDP yang ada, tanpa akun asli. Uji dua aplikasi berbeda secara bergantian, termasuk satu nonbrowser. Mulai dari profil biasa berisi data dan sesi uji. Buka lewat menu yang sama dalam lingkungan Direct, tutup, buka lagi, lalu kembali ke VPN. Buktikan data, sesi, IP dan DNS. Pastikan proses lama tidak mengambil alih. Catat dampak D-Bus, penyimpanan login dan akses lokal. Jika gagal, selesaikan penyebab umum dahulu. Jangan beralih ke profil kosong atau menambah pengecualian per merek.
- [ ] **4B · Pemilihan umum.** Temukan entri terinstal secara dinamis dan tangani aplikasi tanpa entri. Pisahkan identitas aturan dari status instalasi dan sesi. Gunakan operasi add/list/enable/disable/remove yang ada. Uji entri bentrok, hilang, berubah atau tidak aman, pemilihan target baru tanpa kode, migrasi sukarela, JSON v1 dan kompatibilitas aturan lama.
- [ ] **4C · Buka seperti biasa.** Integrasikan pilihan dengan desktop pengguna. Tangani ikon menu, panel, berkas, tautan dan peluncuran lain sesuai [cakupan](EXCLUDE_APP.md). Verifikasi identitas, proses lama, profil, batas proses anak dan status aktual. Pulihkan ikon saat dinonaktifkan atau dicopot. Uji variasi peluncur dengan data tiruan sebelum lab.
- [ ] **4D · Beberapa aplikasi bersamaan.** Ganti batas satu sesi pada guard, rute, DNS dan jurnal. Terapkan forwarding sesuai kondisi jaringan tanpa syarat nama aplikasi. Uji dua sesi dan satu kontrol saat tunnel aktif dan mati. Cabut satu sesi, simulasikan crash dan pemulihan di lab. Buktikan sesi lain, kedua proxy, akses admin dan kebijakan firewall tetap benar.
- [ ] **4E · Penerimaan.** Gabungkan bukti yang masih relevan dan jalankan regresi terdampak pada kandidat akhir. Buktikan persistensi setelah masuk ulang dan boot lab, upgrade serta pencopotan bersih. Catat cakupan per cara buka dan kekurangan di [TESTING.md](TESTING.md). Jangan tutup F08 hanya karena satu contoh lulus. Review sekali sebelum meminta izin merge dan pembaruan VPS.

Satu cabang dan satu PR untuk perubahan terkait. Gunakan lab yang ada. Jangan ulang CI yang sudah lulus pada kode sama. Jangan mengumpulkan daftar aplikasi pengguna, menguji 1Browser, mengubah VPS atau membuat fitur tambahan. Jika pendekatan 4A gagal, catat penghalang dan pilih alternatif terkecil berdasarkan bukti.

## Bukti awal VPS sebelum Tahap 4

- [x] Data pengguna · Ubuntu 24.04.5 LTS, satu rute default IPv4 statis melalui gateway LAN privat /24, systemd-networkd dan systemd-resolved aktif. NetworkManager tidak aktif. Gunakan topologi ini di lab. Dukungan gateway publik di luar cakupan VPS ini.
- [x] Layanan · SSH, XRDP, Tailscale dan Docker aktif. Bridge docker0 sudah ada dengan status linkdown. Unit systemd UFW sebelumnya dilaporkan aktif, tetapi `sudo ufw status verbose` menunjukkan UFW inactive. Unit `nftables.service` loaded, inactive dan disabled. Berkas konfigurasinya memuat `flush ruleset`.
- [x] Firewall lab · Preview dan aktivasi menolak nftables.service yang disabled/inactive. UFW aktif lulus reload, boot, SSH lab dan pemulihan kondisi awal dengan mask permanen manual. [Prosedur](QUICK_START.md#6-lihat-pratinjau-vpn-utama) · [Bukti](TESTING.md#regresi-dns-gateway-docker-dan-ufw)
- [x] Firewall lab PR #7 · Matriks UFW aktif dan nonaktif lulus pada `8f2bfd4`. [Bukti](TESTING.md#firewall-ufw-pr-7)
- [x] Pratinjau · Tampilkan penghalang firewall yang bersamaan, recovery boot, stub resolver, transport profil dan `rp_filter` tanpa perubahan sistem. Pada `9583ff9`, [integrasi](https://github.com/milyarderpro/vpnku/actions/runs/51282007454) dan [kedua skenario boot](https://github.com/milyarderpro/vpnku/actions/runs/51282007311) lulus. Pembaruan berikutnya telah terpasang di VPS.
- [x] Konfirmasi pengguna · SSH dan Remmina ke XRDP memakai IP Tailscale. Docker hanya terpasang, belum digunakan dan tidak ada kontainer berjalan. Ini mencatat kondisi awal, pengujian akses saat VPN aktif masih terbuka.

## Syarat merge Tahap 2B.2 dan 2C

[PR #5](https://github.com/milyarderpro/vpnku/pull/5) sudah digabung lewat `305522f`.

- [x] DNS · Rule penghentian mendahului LAN dan Direct. Di VM, firewall menolak probe DNS yang terikat ke uplink ketika tunnel turun dan tabel guard utama hilang. TAP melihat trafik DNS pada kontrol awal dan nol paket DNS pada kondisi terblokir. Direct aplikasi tetap lulus.
- [x] Gateway · Gateway privat statis lulus aktivasi, boot, SSH lab, pelepasan dan rollback. Preview dan aktivasi menolak gateway publik. Installer terisolasi membuktikan upgrade yang ditolak mempertahankan instalasi lama.
- [x] Docker · Bridge yang muncul setelah aktivasi kehilangan rute balik meski trafik keluar memakai NAT tunnel. TAP melihat nol kebocoran pada skenario VM, termasuk saat tunnel turun. Bridge standar dan restart Docker lulus. Dukungan dinamis masuk backlog.
- [x] Kandidat kode `add2e54` lulus 131 tes unit dan dua workflow GitHub Actions. Syarat teknis merge tahap terpenuhi. [Bukti](TESTING.md#regresi-dns-gateway-docker-dan-ufw)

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
- Pemulihan guard dan restart Docker lulus di VM. [Bukti audit final](TESTING.md#audit-final-2b2-dan-2c)
- Tindak lanjut review R1–R3 mencakup keamanan upgrade, rute publik spesifik, dan probe Docker sebelum SSH. [Cakupan dan bukti](TESTING.md#tindak-lanjut-review-independen)

### 2C · Pengecualian · F08

- [x] Kode dan tes unit untuk satu pengelola aturan untuk `vpn exclude add app|ip|subnet NILAI`, `list`, `enable`, `disable` dan `remove`. Validasi sebelum penerapan. Gunakan pemulihan jaringan 2B.2 untuk perubahan berisiko.
- [x] Kode dan tes mock berbagi logika `vpn run direct APLIKASI` dengan aturan tersimpan `vpn exclude launch ID`. Jalankan sebagai pengguna asal, jangan timpa peluncur bawaan. Tolak proses lama yang jalurnya tidak bisa dipastikan.
- [x] 116 tes unit lulus setelah perbaikan audit 2B.2–2C. Cakupan tambahan meliputi rollback serentak, status IP host, SSH di LAN, konflik pratinjau dan pemeriksaan koneksi aplikasi. [Hasil dan batas bukti](TESTING.md#tahap-2c).
- [x] Lab kernel menguji namespace aplikasi, IP dan subnet, DNS, pencabutan sesi dan dua SOCKS5. Peluncuran aplikasi desktop disimulasikan.
- [x] VM Ubuntu Server menguji SSH saat subnet Direct mencakup LAN dan pemeriksaan DNS serta HTTPS aplikasi saat Docker memblokir atau mengizinkan jalur. Proses grafis diganti dengan `sleep`.

- [x] F08 · Chrome native lulus di VM XFCE/XRDP dengan izin forwarding sementara khusus lab. Sandbox, IP dan DNS, isolasi VPN dan SOCKS5, pencabutan dan cleanup lulus. Kebijakan Docker bawaan menolak peluncuran tanpa kebocoran. [Bukti PR #8](TESTING.md#chrome-direct-pr-8)
- [x] Izin forwarding otomatis khusus sesi Chrome Direct lulus pada kebijakan Docker bawaan. VM membuktikan penolakan firewall eksternal, cleanup dan pemulihan aturan tertinggal. [Bukti forwarding otomatis](TESTING.md#forwarding-otomatis-chrome-direct)

## Tahap 3 · Rilis MVP VPS Ubuntu XFCE

[PR #6](https://github.com/milyarderpro/vpnku/pull/6) sudah digabung lewat `a0670ff`. Isi kode identik dengan `8ec7b21`. Lihat [bukti lab](TESTING.md#tahap-3).

- [x] F01, F13–F15 · 141 tes unit lulus. Lab menguji instalasi ulang, upgrade, pencopotan dengan profil tetap tersimpan dan penolakan akun tanpa izin.
- [x] F03–F08 · Lab menguji dua SOCKS5, DNS, Direct IP dan subnet serta aplikasi uji X11 di XFCE melalui XRDP. Pemilihan Wayland diuji dengan tes unit.
- [x] F09–F10 · VM menguji pemulihan 180 detik, reboot sebelum konfirmasi, konfirmasi bertahan setelah boot dan pelepasan lewat konsol tanpa internet.
- [x] F12 · Lab menguji autostart pilihan, sambung ulang dan perlindungan saat boot tanpa endpoint. Tes unit memeriksa putus manual.
- [ ] Buktikan konsol provider independen, kompatibilitas firewall dan pemulihan di VPS uji.
- [ ] Buktikan sesi dan login baru SSH serta XRDP melalui Tailscale nyata saat aktivasi, putus, sambung ulang dan login baru setelah boot.
- [x] Jenis sesi XFCE melalui XRDP terkonfirmasi X11 dengan DISPLAY `:10.0`.
- [x] F08 · Pemilik memverifikasi IPv4 Chrome Direct dan Chrome biasa di [VPS target](ROADMAP_VPS.md#10-exclude-aplikasi-ip-dan-subnet) pada `ad1c784`.
- [ ] Tuntaskan penerimaan Exclude App umum lewat [Tahap 4](#tahap-4--exclude-app).
- [ ] Lengkapi catatan [syarat rilis VPS](PRD.md#keputusan-terpisah) yang belum terbukti. Jangan ulang aktivasi atau menguji gangguan di PC kerja maupun VPS aktif.

**Backlog setelah MVP VPS** · Menu Gum, topologi tambahan, konektivitas bridge baru dan fitur Tailscale di luar kebutuhan admin. Pertahankan perlindungan trafik meski fitur ditunda.

### Backlog · Satu kunci WireGuard untuk beberapa lokasi

- [ ] Setelah MVP, evaluasi penggunaan satu kunci klien Surfshark untuk profil dengan kunci publik server berbeda. Uji koneksi bergantian dan bersamaan, sambung ulang, isolasi trafik dan IP tiap profil. Cegah dua koneksi bersamaan dengan pasangan identitas klien dan server yang sama. Jangan merekam kunci privat dalam log atau hasil uji.
- Selama kompatibilitas belum terbukti, pertahankan penolakan kunci duplikat. Pekerjaan ini tidak menghambat [pengujian SOCKS5 di VPS](ROADMAP_VPS.md#06-socks5-dan-1browser).

## Pengujian manual 1Browser oleh pengguna

**Hanya pengguna** · AI tidak membuka, menjalankan, mengatur atau menguji 1Browser di PC maupun VPS. Berikan alamat proxy dan hasil CLI. Pengguna menguji browser bila perlu, tanpa menahan pekerjaan teknis lain.

- [ ] Bukti tambahan untuk klaim isolasi browser meliputi DNS, WebRTC, IPv6, UDP/QUIC, sesi saat proxy atau tunnel mati terpisah, restart, ganti lokasi dan akses port dari perangkat lain. Lihat [panduan manual](TESTING.md#pengujian-manual-1browser-oleh-pengguna).
