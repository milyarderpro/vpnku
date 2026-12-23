# VPN Manager · MVP

**Tujuan** · Satu PC Ubuntu Desktop 24.04 bisa memakai dua atau lebih proxy SOCKS5 independen, satu VPN utama untuk sistem, serta pengecualian aplikasi, IP dan subnet. Rilis PC lebih dulu. VPS Ubuntu 24.04 memakai kode yang sama setelah akses jarak jauh terbukti aman.

**Sudah tersedia** · Profil WireGuard, SOCKS5, CLI ringkas dan JSON. **Teruji di lab 2B.2** · VPN utama, kill switch sistem, dan pemulihan jaringan. **Teruji di VM Ubuntu Server** · Boot, pemulihan otomatis, DNS, SSH dan Docker. **Tertunda** · Desktop dan Tailscale nyata. **Direct** · Kode dan tes unit tersedia. Lab menguji jalur jaringan. Peluncuran aplikasi grafis native masih menunggu bukti di desktop. Ikuti [plan](IMPLEMENTATION_PLAN.md) untuk progres dan [panduan CLI](QUICK_START.md) untuk perintah yang sudah ada.

## Batas dukungan MVP PC

- VPN utama menargetkan satu gateway IPv4 LAN privat standar dan Docker bridge standar yang sudah ada saat aktivasi, termasuk restart Docker. Pertahankan localhost, LAN, akses admin dan dua proxy independen.
- Pratinjau harus menjelaskan konfigurasi yang tidak didukung. Tolak aktivasi dan upgrade VPN utama yang terdampak sebelum mengganti berkas atau mengubah jaringan. Instalasi khusus SOCKS5 tetap tersedia.
- Jika jaringan berubah setelah aktivasi, trafik tanpa izin harus tetap diblokir. Bridge baru boleh kehilangan konektivitas hanya jika terbukti tidak bocor. Jangan mengubah firewall pengguna untuk memaksakan kompatibilitas.

## Perilaku yang wajib dipertahankan

| Kondisi | Sistem dan Docker bridge | Proxy 1 | Proxy 2 | Direct dan akses admin |
|---|---|---|---|---|
| Sebelum aktivasi utama | Jaringan bawaan | VPN 1 | VPN 2 | Sesuai konfigurasi |
| Utama aktif | VPN utama | VPN 1 | VPN 2 | Sesuai izin |
| Utama putus atau dihentikan dengan `vpn down` | Diblokir | VPN 1 | VPN 2 | Tetap tersedia |
| VPN 1 atau proksinya mati | Tetap di jalurnya | Gagal tanpa jalur cadangan | VPN 2 | Tetap tersedia |

Berlaku saat jaringan fisik dan layanan pendukung sehat. Komunikasi lokal seperti Hermes ke 9Router tetap lokal. Prioritas jalur adalah kebutuhan lokal, admin dan transport VPN yang terbatas, isolasi profil, aplikasi Direct, tujuan Direct, lalu VPN utama. Aturan global tidak boleh membebaskan trafik profil.

## Kendali pemilik untuk VPN utama

- **Pratinjau** hanya membaca kondisi dan menunjukkan dampak serta alasan bila aktivasi tidak aman. Tidak ada perubahan jaringan, timer, berkas atau layanan.
- **Aktivasi** terpisah dari instalasi. Pemilik memilih profil khusus tanpa port proxy. Selama menunggu konfirmasi, timer memulihkan kondisi sebelumnya jika waktu habis. Beri tahu pemilik bila kondisi sebelumnya memakai IP asli.
- **Setelah konfirmasi**, putus biasa tetap memblokir trafik umum. Untuk kembali ke internet bawaan, pemilik harus memilih secara eksplisit untuk melepas perlindungan setelah melihat peringatan IP asli. Harus bisa dilakukan dari terminal lokal tanpa internet. Pertahankan proxy dan aturan pihak lain.

## Kriteria penerimaan

ID dipertahankan agar hasil audit lama tetap bisa ditelusuri.

| ID | Hasil yang diperlukan |
|---|---|
| F01–F02 | Instalasi ulang menjaga data dan tidak mengaktifkan VPN utama. Impor WireGuard tervalidasi, tanpa perintah tambahan. Tolak konflik port dan kunci. Penggantian gagal bisa dipulihkan. |
| F03–F04 | Dua profil dan satu utama bisa aktif bersamaan. Port tetap di 127.0.0.1 setelah ganti lokasi, tutup terminal dan reboot. Tidak terbuka ke jaringan luar. |
| F05 | AI menyerahkan alamat SOCKS5 dan hasil cek teknis. Hanya pengguna menguji 1Browser. Proxy sehat tidak membuktikan semua trafik browser terisolasi. |
| F06–F07 | Satu profil utama terpisah dari profil proxy. DNS mengikuti jalur. Blokir IPv6 internet yang tidak tercakup. Setelah perlindungan aktif, cegah akses langsung untuk koneksi lama dan baru saat putus, restart dan boot, termasuk Docker bridge. Tolak aktivasi jika perlindungan tidak bisa dipastikan. Untuk MVP, unit `nftables.service` harus absen atau dalam kondisi mask permanen dan tidak berjalan. Laporkan status perlindungan terpisah dari koneksi dan IP. |
| F08 | Izinkan IP atau subnet tertentu dan aplikasi yang dibuka lewat peluncur terkelola atau sekali jalan. Peringatkan penggunaan IP asli. Tolak rute seluruh internet, konflik jalur terlindungi dan penggunaan ulang proses yang salah. Pencabutan juga berlaku pada sesi lama. |
| F09–F10 | Pertahankan akses admin yang digunakan tanpa membuka port baru. Sebelum perubahan berisiko, simpan kondisi terakhir yang baik dan pasang timer pemulihan independen. Tanpa konfirmasi, pulihkan walau terminal tutup atau mesin reboot. Pemulihan eksplisit dapat mengembalikan IP asli. |
| F11 | Periksa DNS dan IP saat tersambung, tersambung ulang atau diminta. IP boleh berubah. Cocokkan IP tunnel dan proxy. Jika IP aktif belum diketahui atau sama, syarat IP unik gagal. |
| F12 | Autostart hanya untuk profil pilihan. Coba sambung ulang setelah gangguan dengan jeda terbatas. Putus manual tidak memicu sambung ulang. Perlindungan utama tetap aktif terlepas dari autostart. |
| F13–F14 | CLI ringkas berbahasa Inggris, detail opsional, log tersaring. Pertahankan JSON versi 1, satu objek tanpa dialog, kode keluar 0–4. Agen hanya boleh memakai hak yang diberikan. |
| F15 | Instalasi dan pencopotan hanya menyentuh komponen milik proyek. Pertahankan data pengguna secara bawaan. Jelaskan dampak pencopotan terhadap perlindungan. |

## Keputusan terpisah

| Keputusan | Syarat |
|---|---|
| Merge tahap | Checklist teknis tahap lulus pada kandidat terkait. Tidak ada risiko keamanan, kehilangan akses atau data, maupun kegagalan fungsi inti yang belum ditangani dalam cakupan dukungan. |
| Rilis PC | Buktikan jalur utama, DNS, isolasi, Direct native, boot NetworkManager dan pemulihan lewat konsol di VM Ubuntu Desktop. Verifikasi Tailscale nyata sebelum mengandalkannya untuk akses admin. |
| Aktivasi VPS | Setelah PC stabil, buktikan kompatibilitas gateway, konsol independen, login SSH baru dan rollback pada VPS uji dengan topologi yang sesuai. |

## Batas keamanan dan rilis

- Satu pemilik tepercaya per mesin. Aplikasi lokal dapat memakai loopback. Operasi jaringan berizin tinggi memeriksa pemanggil dan tindakan. Perubahan utama, Direct, hapus dan pemulihan khusus pemilik. Jangan memberikan sudo bebas atau kunci ke agen. JSON bukan pembatas izin.
- Simpan kunci di direktori root 0700, berkas 0600. Jangan tampilkan rahasia di log, argumen, JSON atau Git. Kunci transaksi dan simpan secara atomik. Pertahankan Netplan, gateway dan aturan pihak lain.
- Instalasi biasa tidak mengaktifkan layanan boot baru atau mengubah jalur jaringan. Kebocoran, kehilangan akses admin, rahasia terlihat atau status siap yang salah menghalangi rilis terkait.
- Pengembangan dan rilis terpisah. Bukti VM desktop diperlukan sebelum aktivasi nyata di PC. Pengembangan bisa berjalan sebelumnya. Pengujian browser tidak menghambat pengerjaan VPN. Klaim keamanan 1Browser menunggu [uji pengguna](TESTING.md#pengujian-manual-1browser-oleh-pengguna).

**Ditunda setelah MVP PC** · Menu Gum, dukungan gateway publik, konektivitas otomatis bridge baru dan Tailscale lanjutan.

**Di luar MVP** · Penguncian dan persetujuan IP, pemantauan IP berkala, rotasi, pengecualian domain, peluncuran aplikasi lewat profil VPN tambahan, aturan per kontainer, dashboard baru, SDK browser, sinkronisasi, backup umum dan pembaruan otomatis. Salinan pemulihan transaksi tetap wajib.
