# VPN Manager — Rencana implementasi v1.0

**Status** · Tahap 1 dalam pengujian · 22 Desember 2026
**Cakupan** · Ubuntu 24.04 di PC dan VPS XFCE · [Kebutuhan produk dan perintah](PRD.md)

Target pertama adalah dua profil 1Browser dengan dua IP keluar berbeda di PC. Berikutnya tambahkan perlindungan sistem dan pengecualian, lengkapi pengoperasian harian, lalu uji di VPS. Setiap tahap menghasilkan sesuatu yang bisa diuji. Kotak centang hanya diisi setelah ada bukti.

## Peta pengerjaan

| Urutan | Hasil yang dapat dipakai | Syarat sebelum lanjut |
|---|---|---|
| 1A–1D | Dua profil WireGuard dan SOCKS5 di PC | Semua uji teknis lulus. Kelayakan integrasi 1Browser dicatat dari uji manual pengguna. |
| 1E | Tampilan CLI dan log | Tes tampilan serta kompatibilitas JSON |
| 2A–2C | VPN sistem dan Direct di PC | Pemulihan, blokir saat putus dan pengecualian lulus |
| 3A–3C | Penggunaan harian dan agen | Status akurat, izin terbatas, reboot aman |
| 4A–4C | Kandidat rilis VPS dan paket v1.0 | Akses admin teruji, hasil uji lengkap dan pencopotan aman |

Gunakan satu repositori dan satu paket Python. Tidak perlu database, API web atau layanan pengendali terpisah yang terus berjalan. systemd mengelola koneksi dan pemeriksaan berkala. Kerjakan perintah CLI minimum bersama fiturnya. Menu cukup memanggil operasi yang sudah lulus uji.

## Tahap 1 — Dua VPN browser di PC

### 1A. Siapkan fondasi dan pemeriksaan mesin · F01, F14, F15

- [x] Ikuti [struktur proyek dan aturan penempatan kode](../README.md#struktur-proyek). Buat paket Python, titik masuk `vpn`, skrip instalasi awal dan tes. Mulai dengan modul CLI, konfigurasi, eksekusi perintah sistem dan pemeriksaan mesin. Tambah modul lain ketika diperlukan.
- [x] Implementasikan `vpn doctor` yang hanya membaca kondisi mesin. Catat versi OS, kemampuan WireGuard dan ruang jaringan, dependensi, rute IPv4/IPv6, DNS, firewall, Docker, Tailscale, port terpakai dan layanan admin. Samarkan data sensitif.
- [x] Gunakan direktori /etc/vpn-manager/ untuk pengaturan permanen, profiles/ di dalamnya untuk rahasia root, /run/vpn-manager/ untuk status sementara dan /var/lib/vpn-manager/ untuk data pemulihan yang harus tahan reboot.
- [x] Pisahkan UI biasa dari operasi admin sejak awal. Gunakan daftar tindakan dan parameter yang dibolehkan, jalankan perintah sistem tanpa menyusun perintah shell dari input, batasi waktu tunggu dan kunci perubahan bersamaan.
- [x] Siapkan tes menggunakan konfigurasi palsu tanpa kunci asli. Bandingkan rute, DNS dan aturan firewall sebelum dan sesudah instalasi.

Pemasangan ulang diuji pada filesystem dan ruang jaringan sementara. Pemeriksaan unit memakai `systemd-analyze verify` dan pemanggilan `daemon-reload` tiruan.

**Lulus bila** pemasangan dua kali tidak mengubah jaringan, tidak membuat layanan ganda dan pemeriksaan memberi pesan yang bisa ditindaklanjuti saat dependensi kurang.

### 1B. Impor dan jalankan dua profil · F02, F03

- [x] Implementasikan impor, daftar, detail, label, ganti konfigurasi dan hapus. Validasi nama aman, panjang nama antarmuka, format kunci, endpoint, alamat, DNS, AllowedIPs dan port. Dukung konfigurasi Surfshark satu peer terlebih dahulu. Tolak parameter tak dikenal dan hook seperti PostUp.
- [x] Baca berkas pilihan dengan izin pengguna pemanggil. Jangan memakai hak root untuk membaca jalur sembarang. Simpan salinan tervalidasi secara atomik. Jangan mengeksekusi berkas impor. Pemulihan biasa sudah diuji. Lihat A1 untuk kegagalan ganda.
- [x] Buat unit systemd per profil. Buat antarmuka WireGuard di host, pindahkan ke ruang jaringan profil, aktifkan loopback, alamat, rute dan DNS khusus profil. Pastikan ruang ini tidak memiliki jalur internet cadangan.
- [x] Pisahkan paket terenkripsi pembentuk tunnel dari trafik aplikasi dan catat rancangan penandaan serta aturan jalur fisik untuk Tahap 2. Audit benturan penanda dengan Tailscale dilakukan sebelum penerapan aturan host.
- [x] Implementasikan up, down dan restart yang aman diulang. Bersihkan komponen milik profil jika gagal di tengah proses. Bedakan keinginan pengguna untuk tersambung dari kondisi koneksi aktual.

Transport WireGuard memakai socket yang dibuat di host. Rencana Tahap 2 adalah memilih penanda dan tabel rute fisik setelah mengaudit aturan serta penanda yang sudah dipakai, termasuk Tailscale. Tahap 1 belum memasang penanda atau aturan rute host.

**Lulus teknis bila** dua tunnel WireGuard dengan alamat internal yang sama dapat aktif bersamaan di lingkungan terisolasi dan mencapai tujuan melalui jalurnya masing-masing. Profil lain dan jaringan ruang luar harus tetap berfungsi saat satu tunnel putus. Uji IP publik Surfshark dilakukan saat pengguna menguji 1Browser.

### 1C. Sambungkan SOCKS5 ke 1Browser · F04, F05, F11

- [x] Jalankan microsocks dengan pengguna layanan terbatas di dalam ruang jaringan profil. Uji pencarian nama domain dari sana. Jangan memakai resolver loopback host yang tidak tersedia di ruang profil.
- [x] Sediakan pendengar di 127.0.0.1 pada port tetap. Uji penghubung melalui socket Unix berizin terbatas ke proses di dalam ruang profil. Penghubung hanya boleh menuju SOCKS5 profil tersebut. Hindari membuat gateway internet tambahan.
- [x] Pastikan port gagal dipasang jika sudah terpakai. Jangan memilih port pengganti diam-diam. Tutup sesi terkait ketika proxy dihentikan atau profil diganti.
- [x] Buat pemeriksaan IP dari dalam ruang profil dan lewat SOCKS5 dengan resolusi nama di sisi proxy. Bandingkan keluarga alamat yang sama. Tampilkan IP, waktu, hasil DNS dan duplikat. Uji logika duplikat dengan hasil simulasi jika IP nyata selalu berbeda.
- [x] Sediakan port yang dipilih pengguna dan panduan contoh alamat 127.0.0.1 dengan port 1081 dan 1082. Pengaturan M1 dan M2 dilakukan pengguna.

Tes kernel terisolasi memverifikasi dua tunnel, DNS di jalur proxy, port tetap, konflik port, dan perilaku saat putus. Pengguna mengonfirmasi IP kedua profil 1Browser cocok dengan IP proxy Surfshark. Perbandingan terukur dengan IP host masih terbuka.

**Lulus teknis bila** dua jalur proxy mencapai tujuan yang benar, DNS diselesaikan lewat jalur profil, pengukuran IP tunnel dan SOCKS5 cocok dalam keluarga alamat yang sama, serta port menolak koneksi lewat alamat non-loopback di lingkungan uji. Jika microsocks gagal memenuhi tes DNS atau pemutusan, uji kandidat lain sebelum lanjut.

### 1D. Verifikasi teknis dan panduan 1Browser · F03–F05, F11

#### Pengujian teknis oleh implementer

[Audit Tahap 1](AUDIT_TAHAP_1.md) menemukan kasus yang belum dicakup tes awal.

- [x] A1 · Pertahankan konfigurasi lama ketika verifikasi dan penghentian pengganti sama-sama gagal.
- [x] A1 lanjutan · Tolak impor dan penggantian konfigurasi selama pemulihan masih tertunda. Uji kembali setelah pemulihan selesai.
- [x] A2 · Hentikan proxy dengan sesi terbuka tanpa penghentian paksa dan pastikan tes membedakan keduanya.
- [x] A3 · Gagalkan pemeriksaan keunikan saat IP profil aktif belum diketahui.
- [x] A4 · Pisahkan tes penggantian profil dari direktori sistem terpasang.
- [x] A5 · Bedakan informasi jaringan bawaan dari hasil pengukuran host.

Kotak A1–A5 mencatat perbaikan kode dan bukti otomatis. Uji pemulihan A1 dan pembandingan IP publik host tanpa profil aktif masih terbuka. Lihat [tindak lanjut audit](AUDIT_TAHAP_1.md#tindak-lanjut-per-temuan).

- [x] Jalankan tes unit untuk impor, tindakan admin, status JSON, penolakan konflik, rollback, DNS dan duplikat IP.
- [x] Pasang ulang dua kali di lingkungan terisolasi. Bandingkan rute, resolver dan firewall sebelum dan sesudah. Validasi unit systemd dan aturan sudo.
- [x] Jalankan dua tunnel WireGuard secara bersamaan di namespace terpisah. Ukur DNS, IP HTTPS tunnel dan SOCKS5 serta kesiapan IP unik memakai layanan uji terisolasi.
- [x] Putuskan tiap tunnel dengan proxy tetap hidup. Hentikan tiap proxy dengan tunnel tetap hidup. Uji koneksi lama, permintaan baru dan profil lain. Pulihkan di port yang sama.
- [x] Uji IPv6 tanpa rute yang didukung, UDP SOCKS5, konflik port dan akses melalui alamat selain loopback. Bandingkan keadaan jaringan ruang luar sebelum dan sesudah.
- [x] A2 · Konfirmasi penghentian normal kedua layanan proxy vpn01 di systemd setelah pembaruan, vpn02 tetap sehat dan port 1081 bisa dipakai kembali.
- [x] Konfirmasi kedua profil memakai relay terbaru dan pemeriksaan IP unik menyatakan kedua IP berbeda setelah vpn02 dimulai ulang di port 1082.
- [ ] Uji lifecycle unit di systemd yang berjalan, termasuk koneksi yang bertahan setelah terminal ditutup.
- [x] Dokumentasikan [hasil teknis dan cara uji](TESTING.md#pengujian-teknis-oleh-implementer) serta [cara memasang dan memakai CLI](QUICK_START.md).

#### Pengujian manual 1Browser oleh pengguna

- [x] Dua profil Surfshark nyata aktif. Pengguna mengonfirmasi IP kedua browser cocok dengan SOCKS5 masing-masing dan berbeda satu sama lain.
- [x] Pengguna mengonfirmasi hasil sesuai harapan saat `vpn down vpn01`. M1 kehilangan akses, M2 dan komputer tetap berjalan. Setelah `vpn up vpn01`, proxy sehat lagi di port yang sama. Lihat A2 untuk proses penghentian.
- [x] IP publik host sama saat dua profil aktif dan saat hanya vpn02 aktif.
- [ ] Bandingkan IP publik host tanpa VPN profil aktif dengan kondisi dua profil aktif di PC uji.
- [ ] Amati DNS, WebRTC, IPv6 dan UDP/QUIC dari browser dengan permintaan baru. Periksa kemungkinan koneksi langsung.
- [ ] Matikan proxy dan tunnel secara bergantian. Periksa permintaan baru dan lama di kedua profil, lalu pulihkan.
- [ ] Ulangi setelah restart browser, terminal ditutup dan penggantian konfigurasi. Uji port dari perangkat lain di jaringan yang pengguna kelola.
- [ ] Catat versi 1Browser, pengaturan dan hasil. Tahan klaim isolasi browser bila trafik langsung masih terlihat.

**Penutupan teknis** ditentukan oleh checklist implementer. Pengujian browser dijalankan pengguna dengan mengikuti [panduan manual](TESTING.md#pengujian-manual-1browser-oleh-pengguna). Kelayakan integrasi browser menunggu hasil manual tersebut.

## Tahap 1E — Tampilan CLI dan log · F13, F14

- [x] Ringkas perintah harian dan tampilkan alamat SOCKS5 yang mudah disalin.
- [x] Urutkan log tersaring menurut waktu lokal dan bedakan tingkat pesan.
- [x] Uji keluaran ringkas, detail, JSON, warna dan terminal sempit.
- [x] Verifikasi tampilan ringkas di PC setelah pembaruan melalui `vpn status`, `vpn proxy list` dan `vpn logs vpn01`.

## Tahap 2 — VPN utama dan pengecualian di PC

### 2A. Bangun pemulihan sebelum mengubah jalur utama · F09, F10

- [ ] Siapkan pratinjau perubahan dan ID transaksi. Simpan keadaan jaringan yang relevan, pengaturan terakhir yang baik dan daftar perubahan milik VPN Manager. Jangan memulihkan dengan menghapus seluruh firewall.
- [ ] Jadwalkan pemulihan melalui systemd sebelum menjalankan perubahan. Gunakan batas awal 180 detik yang bisa diubah. Tolak penerapan jika timer gagal dibuat. Simpan penanda transaksi agar reboot di tengah perubahan memicu pemulihan sebelum layanan pengguna dibuka.
- [ ] Implementasikan confirm dan rollback berdasarkan ID. Tolak ID lama atau transaksi kedua. Pastikan persetujuan dan timer tidak saling mendahului. Sediakan emergency-reset yang hanya dapat dijalankan pemilik dengan peringatan IP asli.
- [ ] Uji perubahan kecil di mesin uji. Tutup terminal tanpa konfirmasi, hentikan proses pengatur, coba ID salah dan reboot di tengah transaksi. Uji juga konfirmasi yang sah lalu tunggu melewati batas timer.

**Lulus bila** perubahan tanpa konfirmasi selalu kembali ke kondisi sebelumnya dan perubahan yang sah bertahan. Simpan petunjuk pemulihan lokal yang bisa dibaca tanpa internet.

### 2B. Aktifkan VPN sistem beserta blokir saat putus · F03, F06, F07, F09

- [ ] Rancang tabel rute terpisah dan aturan nftables milik aplikasi. Pertahankan gateway asli dan Netplan. Pisahkan koneksi admin, jaringan lokal yang dibutuhkan, transport VPN dan trafik umum. Batasi pengecualian transport ke paket yang memang dibutuhkan.
- [ ] Pasang perlindungan sebelum mengganti rute. Lindungi trafik host dan trafik yang diteruskan dari Docker bridge. Periksa backend firewall Docker yang aktif. Jangan mengubah aturan Docker secara membabi buta. Jika kombinasi belum didukung, hentikan aktivasi dengan alasan jelas.
- [ ] Aktifkan satu VPN utama melalui transaksi aman. Arahkan DNS sistem melalui VPN, tangani resolusi awal endpoint saat jaringan diblokir dan cegah DNS umum keluar lewat ISP. Lindungi IPv6 atau blokir akses internet IPv6 yang tidak tercakup.
- [ ] Uji Git, APT, API eksternal, Docker bridge, Hermes ke 9Router di 127.0.0.1 port 20128 dan dua proxy. Pastikan paket pembentuk vpn01 dan vpn02 tetap melewati jaringan fisik.
- [ ] Putuskan VPN utama secara manual dan simulasikan endpoint tidak merespons saat antarmuka masih aktif. Uji sambungan lama dan baru. Ulangi setelah Docker dimulai ulang. Pertahankan blokir sampai VPN pulih atau pemilik menjalankan pemulihan eksplisit.

**Lulus bila** host dan Docker memakai IP utama ketika sehat, gagal mengakses internet saat putus, dan kedua profil, jaringan lokal serta akses admin yang disetujui tetap berfungsi.

### 2C. Tambahkan Direct dan peluncur aplikasi · F08, F13

- [ ] Implementasikan aturan IP dan subnet untuk host. Validasi format, tolak rute seluruh internet dan benturan dengan jaringan terlindungi. Tampilkan dampak sebelum diterapkan. Dukung daftar, aktifkan, nonaktifkan dan hapus dengan ID.
- [ ] Implementasikan peluncuran aplikasi sekali jalan melalui Direct atau profil tertentu. Pilih mekanisme isolasi proses yang berhasil diuji dengan aplikasi grafis Ubuntu. Jalankan aplikasi sebagai pengguna asal dan pastikan DNS mengikuti jalurnya.
- [ ] Buat peluncur terkelola untuk pengecualian aplikasi permanen. Jangan menimpa peluncur bawaan. Deteksi penggunaan kembali proses lama. Hentikan dengan petunjuk yang jelas bila jalur tidak dapat dijamin.
- [ ] Uji aplikasi biasa dan Direct secara bersamaan. Matikan VPN utama. Direct harus tetap berjalan dan aplikasi biasa harus terblokir. Uji tujuan yang sama melalui M1 agar pengecualian global tidak membuka jalur keluar profil.
- [ ] Uji pencabutan aturan, termasuk sesi lama. Hentikan aliran Direct yang sudah tidak diizinkan atau minta aplikasi ditutup sebelum menyatakan pencabutan selesai.

**Lulus bila** hanya koneksi yang disetujui memakai IP asli. Uji aplikasi, IP tunggal dan subnet secara terpisah. Domain dan wildcard tetap ditunda.

## Tahap 3 — Operasi harian dan agen

### 3A. Lengkapi pemeriksaan dan kebijakan IP · F11, F12

- [ ] Terapkan status dan alasan sesuai PRD. Periksa saat tersambung, berkala dan atas permintaan. Gunakan waktu awal 60 detik dan masa berlaku 120 detik yang bisa diubah. Pisahkan kegagalan layanan cek IP dari gangguan tunnel.
- [ ] Terapkan Normal, Notify sebagai bawaan dan Strict. Dalam Strict, tahan akses pengguna sebelum verifikasi. Izinkan hanya pemeriksaan terbatas, simpan IP acuan dan minta persetujuan pemilik untuk IP baru. Batalkan persetujuan jika IP sudah berubah lagi.
- [ ] Uji dengan simulasi IP sama, IP berubah, hasil kedaluwarsa, DNS gagal, layanan pemeriksa mati dan respons terlambat dari koneksi lama. Jangan biarkan hasil sesi sebelumnya menimpa sesi baru.
- [ ] Uji Strict pada profil tambahan dan utama. Pastikan blokir meliputi sesi lama saat perubahan terdeteksi tanpa memutus akses admin.

**Lulus bila** keputusan kesiapan selalu sesuai bukti terkini, termasuk saat IP belum diketahui atau duplikat. Catat batas waktu deteksi perubahan IP di tengah sesi.

### 3B. Otomatisasi dan ketahanan reboot · F07, F12

- [ ] Tambahkan percobaan ulang dengan jeda bertambah dan batas maksimum. Jangan merotasi lokasi. Putus manual membatalkan percobaan ulang sampai pengguna menyambung lagi atau autostart berlaku pada boot berikutnya.
- [ ] Pisahkan pengaturan perlindungan utama dari autostart. Setelah perlindungan diaktifkan, muat blokir sebelum jaringan umum dan Docker bisa keluar. Jika VPN utama tidak dimulai otomatis, tampilkan alasan internet masih diblokir.
- [ ] Uji reboot dengan endpoint tidak tersedia, restart layanan, Wi-Fi ke Ethernet, hotspot, DHCP, suspend dan resume. Pantau dari awal boot agar kebocoran singkat tidak terlewat. Perbarui rute transport saat gateway berubah.

**Lulus bila** koneksi pulih tanpa membuka akses langsung yang tidak diizinkan. Autostart hanya menyalakan profil pilihan.

### 3C. Selesaikan Gum, JSON dan izin · F13, F14

- [ ] Hubungkan menu Gum ke operasi yang sama dengan CLI. Tampilkan profil utama, status perlindungan, IP, port, waktu pemeriksaan, aturan Direct dan langkah perbaikan.
- [ ] Lengkapi perintah di PRD. Uji JSON satu objek, versi skema, kode keluar 0–4, kesiapan dengan syarat IP unik dan perilaku tanpa terminal interaktif.
- [ ] Uji sebagai agen yang hanya diizinkan mengoperasikan vpn01. Tolak perubahan vpn02, VPN utama, Direct, persetujuan IP, pemulihan, pembacaan kunci dan eksekusi bebas sebagai root.
- [ ] Jalankan operasi bersamaan dari menu dan CLI. Pastikan tidak ada aturan ganda atau kondisi setengah berubah. Periksa log dan pesan kesalahan dengan rahasia tiruan.

**Lulus bila** pengguna bisa menyelesaikan alur harian lewat menu dan agen bisa membuat keputusan dari JSON tanpa dialog atau izin berlebihan.

## Tahap 4 — VPS dan rilis

### 4A. Persiapan VPS · F01, F09, F10

- [ ] Jalankan pemeriksaan baca-saja. Catat interface, gateway, SSH NAT, jalur balasan, jaringan Tailscale, DNS, Docker dan akses desktop. Periksa dukungan provider untuk WireGuard dan ruang jaringan.
- [ ] Uji console provider atau jalur pemulihan setara yang tetap berfungsi saat jaringan VPS gagal. noVNC yang berjalan di dalam VPS tidak cukup sebagai satu-satunya cadangan.
- [ ] Pertahankan sesi SSH awal. Uji pemulihan otomatis dengan perubahan kecil sebelum mengaktifkan VPN utama. Siapkan aturan balasan SSH melalui jalur asal dan pertahankan transport Tailscale. Jangan membuka XRDP atau noVNC ke publik.

**Lulus bila** pemulihan tanpa terminal sudah terbukti di VPS. Jika belum, lanjutkan pengujian PC dan tunda perubahan jalur utama VPS.

### 4B. Uji penerapan nyata · F03–F12

- [ ] Ulangi tahap browser di VPS dengan kunci tersendiri. Jalankan 1Browser di VPS dan lihat melalui Remmina. Gunakan alamat loopback VPS.
- [ ] Aktifkan VPN utama dengan timer. Buka sesi SSH NAT baru, uji koneksi Tailscale baru, login XRDP baru, SFTP, noVNC privat dan layanan lokal yang digunakan. Konfirmasi hanya setelah semua jalur yang diperlukan berhasil.
- [ ] Ulangi pengujian saat VPN utama mati, profil mati, Docker dimulai ulang dan VPS reboot. Uji juga satu transaksi tanpa konfirmasi untuk membuktikan pemulihan.

**Lulus bila** sesi administrasi baru bisa dibuka saat VPN utama sehat maupun putus, termasuk setelah reboot. Sesi lama yang masih hidup belum cukup sebagai bukti.

### 4C. Pengemasan dan keputusan rilis · F01–F15

- [ ] Lengkapi installer, instalasi ulang dan pencopotan. Tawarkan pilihan mempertahankan data. Jelaskan risiko akses langsung ketika perlindungan dihapus. Jangan menghapus konfigurasi pengguna atau aturan pihak lain tanpa izin.
- [ ] Buat panduan mulai cepat, contoh JSON, daftar batas dukungan, pemecahan masalah dan panduan pemulihan lewat console. Pastikan dokumentasi bisa dibaca offline.
- [ ] Jalankan tes otomatis tanpa perubahan jaringan untuk setiap perubahan kode. Jalankan tes jaringan berizin admin hanya di lingkungan uji yang disiapkan. Ulangi tes nyata di PC dan VPS sebelum memberi label v1.0.
- [ ] Isi bukti uji di bawah. Jangan menandai lulus dari simulasi saja untuk pengujian browser, boot, Docker dan akses VPS.

## Catatan uji rilis

Ganti tanda kosong dengan hasil, tanggal dan lokasi bukti. Gunakan “tidak berlaku” hanya untuk layanan opsional yang tidak terpasang dan tuliskan alasannya. Samarkan IP, identitas mesin dan data sensitif. Jangan menyimpan kunci atau konfigurasi asli di repositori.

| Skenario | PC | VPS | Bukti yang diperlukan |
|---|---|---|---|
| Instalasi, impor dan ganti konfigurasi · F01–F02 | — | — | Kondisi sebelum dan sesudah, uji input salah |
| Dua browser dan isolasi proxy · F03–F05 | Sebagian, lihat [audit](AUDIT_TAHAP_1.md) | — | IP cocok, uji kebocoran dan pemutusan terpisah |
| VPN utama dan Docker · F06–F07 | — | — | Jalur sehat, putus dan reboot |
| Direct · F08 | — | — | Uji aplikasi, IP, subnet dan pencabutan |
| Admin dan pemulihan · F09–F10 | — | — | Login baru dan rollback tanpa terminal |
| IP, reconnect dan autostart · F11–F12 | — | — | Duplikat, perubahan IP, gangguan dan pemulihan |
| Menu, CLI dan agen · F13–F14 | — | — | JSON, akses ditolak dan operasi bersamaan |
| Pemeliharaan · F15 | — | — | Log aman, instalasi ulang dan pencopotan |

**Keputusan rilis** · Tahan rilis jika ada trafik terlindungi keluar lewat IP asli, profil berpindah jalur, kunci terlihat, pemeriksaan memberi status siap yang keliru, atau akses admin gagal dipulihkan. Jika waktu terbatas, pertahankan versi uji browser dan selesaikan masalah sebelum memperluas cakupan.

## Rujukan teknis untuk implementasi

- [WireGuard dan ruang jaringan Linux](https://www.wireguard.com/netns/) menjelaskan lokasi socket pembentuk tunnel.
- [Proxy Chromium](https://chromium.googlesource.com/chromium/src/+/HEAD/net/docs/proxy.md) menjelaskan batas SOCKS5. Perilaku 1Browser tetap harus diuji langsung.
- [Docker dan firewall](https://docs.docker.com/engine/network/packet-filtering-firewalls/) menjelaskan interaksi jaringan Docker dengan aturan host.
- [Tailscale bersama VPN lain](https://tailscale.com/docs/reference/faq/other-vpns) membahas kemungkinan konflik jalur.
