# VPN Manager · Rencana implementasi

**Installer dan lab kernel 2B.2–2C lulus di GitHub Actions setelah perbaikan verifikasi antarmuka nftables.** Boot, pemulihan, SSH dan Docker lulus di VM Ubuntu Server. Desktop dan Tailscale nyata masih tertunda. [PRD](PRD.md) memuat syarat produk.

## Aktif · Syarat merge Tahap 2B.2 dan 2C

Lanjutkan di PR #5. Review atas `0cea092` menerima R1 dan R3. R2 lulus untuk rute publik tambahan yang diuji. Selesaikan hanya poin berikut dan regresi terkait.

- [ ] DNS · Jika pencarian DNS sistem melalui VPN gagal, hentikan sebelum aturan LAN dan Direct. Di VM, uji resolver LAN yang terikat ke antarmuka fisik saat tunnel turun dan tabel guard hilang. Pastikan probe berjalan dan tidak ada paket DNS keluar lewat jalur fisik.
- [ ] Gateway · Tolak gateway publik atau jalur yang tidak bisa dijamin saat pratinjau, aktivasi dan upgrade VPN utama yang terdampak. Buktikan penolakan sebelum perubahan, instalasi lama tetap utuh, dan gateway privat yang didukung tetap berfungsi.
- [ ] Docker · Uji bridge yang muncul setelah aktivasi. Buktikan trafik umum tidak bocor saat tunnel turun. Jika hanya konektivitas yang gagal, dokumentasikan batasnya dan tunda dukungan dinamis. Pertahankan konektivitas bridge standar yang sudah ada saat aktivasi dan uji restart.
- [ ] Cocokkan tes unit, integrasi dan VM GitHub Actions dengan kandidat kode gabungan. Tinjau perubahan dan regresi terkait saja. Jika syarat merge di [PRD](PRD.md#keputusan-terpisah) terpenuhi, tutup review teknis. Merge tetap menunggu instruksi pengguna.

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

## Tahap 3 · Rilis PC

- [ ] Di VM Ubuntu Desktop 24.04, uji boot dengan NetworkManager, sesi grafis dan pemulihan lewat konsol saat guard gagal. Uji Direct dengan aplikasi native di Wayland. Verifikasi Tailscale nyata jika dipakai untuk akses admin.

- [ ] F12 · Gunakan systemd untuk autostart pilihan dan pemulihan setelah gangguan. Uji putus manual, pergantian gateway dan pemulihan tanpa akses langsung yang tidak diizinkan.
- [ ] F13–F14 · Pertahankan CLI ringkas dan JSON versi 1 untuk status, sambung, putus dan pengecualian. Uji izin agen terbatas, penolakan operasi pemilik dan transaksi bersamaan. Jangan membuat sistem akun baru.
- [ ] F01, F15 · Pastikan pemasangan ulang dan pencopotan aman. Perbarui panduan pakai dan pemulihan hanya untuk perubahan yang terlihat pengguna.
- [ ] Sebelum aktivasi nyata, verifikasi di VM Ubuntu terpisah yang disetujui. Buktikan timer systemd memulihkan jaringan saat CLI mati, konfirmasi sah bertahan dan pelepasan perlindungan bisa dilakukan tanpa internet. Gabungkan pengujian boot tanpa endpoint dan pemulihan transaksi terputus dalam satu skenario. Bandingkan IP host sebelum dan sesudah dua proxy aktif dengan VPN utama belum diaktifkan. Cek terminal ditutup, penggantian gagal pada profil uji dan port setelah reboot. Gabungkan uji utama, Docker, Direct, akses admin dan rollback. Gunakan kembali bukti 2A–2C yang masih berlaku.

**Backlog setelah MVP PC** · Menu Gum, gateway publik, konektivitas bridge baru dan Tailscale lanjutan. Pertahankan perlindungan trafik meski fitur ditunda.

## Tahap 4 · VPS setelah PC stabil

Semua uji dilakukan pada VPS uji terpisah yang disetujui. Jangan gunakan VPS aktif.

- [ ] Pastikan console provider atau jalur pemulihan independen bekerja. Audit SSH NAT, rute balasan, Tailscale dan layanan yang digunakan. Uji rollback kecil tanpa konfirmasi sebelum aktivasi utama.
- [ ] Pertahankan sesi awal. Sebelum konfirmasi, uji login baru melalui jalur yang dipakai seperti SSH dan XRDP privat. Uji kondisi putus dan boot pada VPS uji terpisah, bukan VPS aktif. Periksa Docker serta proxy melalui CLI. Tunda aktivasi VPS bila akses cadangan gagal.

## Pengujian manual 1Browser oleh pengguna

**Hanya pengguna** · AI tidak membuka, menjalankan, mengatur atau menguji 1Browser di PC maupun VPS. Berikan alamat proxy dan hasil CLI. Pengguna menguji browser bila perlu, tanpa menahan pekerjaan teknis lain.

- [ ] Bukti tambahan untuk klaim isolasi browser meliputi DNS, WebRTC, IPv6, UDP/QUIC, sesi saat proxy atau tunnel mati terpisah, restart, ganti lokasi dan akses port dari perangkat lain. Lihat [panduan manual](TESTING.md#pengujian-manual-1browser-oleh-pengguna).
