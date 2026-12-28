# Catatan pengujian Tahap 1

## Pengujian teknis oleh implementer

Pengujian memakai Ubuntu 24.04, Python 3.12 dan kernel WireGuard asli. Tes jaringan masuk ke namespace sementara sebelum mengubah antarmuka atau firewall. Dua peer WireGuard, DNS, dan layanan HTTPS cek IP berjalan secara lokal di lingkungan uji. Simpan kunci, alamat asli, tangkapan paket mentah dan data sesi di luar repositori.

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests/unit -v
bash tests/integration/check-installer.sh
bash tests/integration/run-isolated.sh
```

Tes kernel memerlukan dukungan `unshare` untuk user namespace, mount namespace dan network namespace. Siapkan `wg`, `microsocks`, `curl`, `openssl`, `ip` dan `nft` di lingkungan uji. Bila paket `wireguard-tools` dan `microsocks` diekstrak ke folder sementara, arahkan `VPN_MANAGER_TEST_BIN_DIR` ke folder yang berisi biner keduanya. Pengujian installer menjalankan skrip yang sama dua kali di filesystem sementara dengan `daemon-reload` tiruan, lalu memvalidasi tiga unit menggunakan `systemd-analyze verify`.

| Skenario | Hasil |
|---|---|
| Masukan, izin, kode keluar JSON, simpan atomik, port dan kunci bentrok, pemulihan konfigurasi | Tes unit lulus memakai data tiruan. |
| Instalasi ulang, izin berkas, satu aturan sudo, unit dan jaringan sebelum/sesudah | Lulus di lingkungan terisolasi dengan `daemon-reload` tiruan. |
| Dua tunnel independen dengan alamat internal sama | Lulus memakai kernel WireGuard dan dua peer lokal yang aktif bersamaan. |
| DNS melalui tunnel dan SOCKS5, IP HTTPS, kesiapan unik melalui CLI | Lulus dengan DNS dan sumber IP HTTPS lokal. Tes memakai jembatan admin serta laporan state systemd tiruan untuk mengakses CLI di lingkungan uji. |
| Proxy mati, tunnel mati dengan proxy hidup, sesi lama dan permintaan baru | Lulus untuk kedua profil. Profil sebelah tetap merespons. |
| IPv6, UDP SOCKS5, port selain loopback dan konflik port | Lulus di jaringan terisolasi. Permintaan IPv6 tanpa rute tunnel dan UDP ASSOCIATE ditolak. Port juga menolak koneksi ke alamat non-loopback serta bind kedua. |
| Rute IPv4/IPv6, DNS dan firewall ruang jaringan luar | Snapshot sebelum dan sesudah cocok di uji installer dan uji kernel. |
| Lifecycle unit systemd sungguhan dan tutup terminal | Pengguna sudah membuktikan dua profil Surfshark dan pemutusan terpisah di 1Browser. Audit mencatat timeout pada worker lama. Penghentian worker baru vpn01 lulus di PC. Tutup terminal dan reboot belum diuji. |

### Bukti otomatis setelah audit

| Pemeriksaan | Hasil |
|---|---|
| Unit test tanpa sudo | 43 lulus, 0 gagal. Meliputi A1–A5. Dijalankan sebagai akun biasa pada PC yang sudah terpasang dan di filesystem terisolasi tanpa instalasi. |
| Installer dua kali | Lulus dengan pemanggilan `daemon-reload` tiruan. Data contoh, izin, aturan sudo, tiga unit systemd dan snapshot jaringan diperiksa. |
| Dua tunnel, SOCKS5, DNS, HTTPS, IP unik dan cek host | Lulus dengan kernel WireGuard sungguhan dan server DNS/HTTPS lokal yang dikendalikan. IP host uji diukur dari namespace luar. |
| Shutdown relay dan proses microsocks | Lulus dengan SIGTERM dan exit 0 dalam empat detik untuk setiap penghentian yang dinilai. Kasus tanpa sesi, diam, aktif dan banyak sesi lulus. Penghentian paksa hanya untuk pembersihan tes yang sudah gagal. |
| Pemeriksaan kualitas | Ruff, sintaks Bash dan `git diff --check` lulus. |

**Audit ulang A1** · 46 tes unit lulus tanpa sudo, termasuk tiga kasus tambahan untuk impor, penggantian konfigurasi dan perubahan port profil lain saat pemulihan tertunda. Uji pemasangan ulang, dua tunnel terisolasi, shutdown, Ruff dan `git diff --check` lulus. Pengguna kemudian memasang pembaruan melalui terminal PC.

### Hasil PC setelah pembaruan

Pada 22 Desember 2026, pembaruan dipasang pukul 15.49 WIB. Kedua layanan proxy vpn01 mulai pukul 15.51.00 dan mencatat `Deactivated successfully` pukul 15.58.06 tanpa timeout atau penghentian paksa. Jumlah sesi browser terbuka saat itu tidak tercatat. VPN02 tetap sehat di port 1082. VPN01 aktif kembali pukul 15.58.30 dengan port 1081, DNS lulus dan IP proxy cocok dengan tunnel.

IP publik host sama ketika kedua profil aktif dan ketika hanya vpn02 aktif. Belum ada pengukuran saat kedua profil mati.

Pada 16.00 WIB, kedua layanan proxy lama vpn02 berhenti normal. Layanan baru mulai pukul 16.00.24 di port 1082. Layanan vpn01 tetap aktif sejak 15.58.30. Berkas relay yang terpasang cocok dengan repositori dan keempat proses mulai setelah pembaruan. Penghentian versi baru sudah diuji pada vpn01.

Setelah vpn02 tersambung kembali, DNS kedua profil lulus dan IP proxy cocok dengan tunnel masing-masing. `vpn check --duplicates` menyatakan kedua IP berbeda. IP publik host yang diukur lewat `vpn status --host-ip` tetap sama dengan pengukuran sebelumnya.

### Verifikasi setelah pembaruan di PC uji

1. Dari akun pemilik, jalankan `bash scripts/install.sh`. Lihat profil tersimpan dengan `vpn list` dan cek kondisi awal dengan `vpn status --json`. Profil yang aktif saat pemasangan masih menjalankan worker lama hingga dimulai ulang.
2. Pada waktu uji yang memang boleh memutus satu profil, hentikan lalu nyalakan kembali profil uji agar worker baru dimuat. Jika penghentian pertama melaporkan timeout worker lama, tinjau `vpn logs NAMA` dan pastikan tunnel lama sudah berhenti sebelum menjalankan `vpn up NAMA`. Uji satu profil setiap kali agar profil pembanding tetap berjalan.
3. Dengan worker baru dan beberapa sesi SOCKS5 masih terbuka, jalankan `vpn down NAMA --json`. Harapkan `tunnel_unit=inactive`, `tunnel_link=down`, `proxy_unit=inactive`, `proxy_listening=false`, `state=inactive` dan `ready=false`. Periksa `systemctl show -p ActiveState -p Result vpn-manager-proxy@NAMA.service vpn-manager-socks@NAMA.service`; harapkan `inactive` dan `success`. Lihat `vpn logs NAMA` bila ada kegagalan. Nyalakan kembali profil dan pastikan port tetap sama serta profil sebelah tetap berfungsi.
4. Uji `vpn replace` yang gagal dengan data uji dan profil khusus uji. Harapkan nama, label, port dan konfigurasi sebelumnya dipertahankan. Jika `replacement_pending=true`, periksa log lalu jalankan `vpn down NAMA` untuk menyelesaikan pemulihan. Jalankan `vpn up NAMA` setelah pemulihan selesai.
5. Untuk mengukur IP host, jalankan `vpn status --host-ip --json` sebelum dan sesudah mengaktifkan kedua profil di PC uji. Hanya bandingkan pengukuran dengan `host_ip_check.state=verified`. Mode konfigurasi ada di `host_network`, dan perintah meminta IPv4 publik ke `api.ipify.org` melalui HTTPS. Setelah kedua profil aktif, jalankan juga `vpn check --duplicates --json`.

Catat hasil uji systemd pada worker baru dan perbandingan IP host. Hasil lab di atas tidak menutup checklist manual yang masih terbuka.

### Verifikasi lifecycle unit di Ubuntu uji

Pada mesin Ubuntu uji yang menjalankan systemd, pasang VPN Manager dari akun pemilik. Gunakan dua konfigurasi WireGuard yang sudah disiapkan untuk lingkungan uji.

1. Jalankan `vpn up` untuk dua profil. Pastikan tiga unit per profil terlihat aktif dengan `systemctl is-active vpn-manager@vpn01.service vpn-manager-socks@vpn01.service vpn-manager-proxy@vpn01.service`. Ganti `vpn01` sesuai nama profil.
2. Tutup terminal yang menjalankan `vpn up`. Buka terminal baru, ulangi pemeriksaan unit dan jalankan `vpn ready <profil> --unique` pada kedua profil. Unit, port, DNS dan hasil IP diharapkan tetap berfungsi.
3. Putuskan satu profil melalui `vpn down`, periksa layanan profil tersebut berhenti, lalu ulangi pemeriksaan untuk profil sebelah. Nyalakan ulang profil yang diputus dan periksa portnya masih sama.
4. Di mesin uji, lakukan satu reboot dan pastikan port tiap profil masih tercatat. Sambungkan kembali secara manual dan periksa port aktual serta hasil IP.

Bukti uji otomatis Tahap 1 memakai peer WireGuard lokal. IP publik Surfshark, perangkat LAN terpisah dan perilaku 1Browser punya checklist sendiri di bawah.

## Pengujian manual 1Browser oleh pengguna

Pakai dua konfigurasi Surfshark nyata dengan pasangan kunci berbeda dan dua profil browser khusus uji. Beri jeda agar koneksi baru benar-benar melewati jaringan. Periksa hasil setiap langkah dari kedua profil.

| Langkah | Hasil yang diharapkan |
|---|---|
| Jalankan `vpn up` untuk dua profil dan cek `vpn ready <profil> --unique`. Catat perbandingan IP host dengan IP tunnel serta SOCKS5. Gunakan URL pemeriksa IP baru atau cache yang dinonaktifkan. | IP tunnel dan SOCKS5 cocok per profil. Kedua IP Surfshark berbeda. IP host tetap sama sebelum dan sesudah kedua profil tersambung. |
| Atur M1 dan M2 lewat pengaturan SOCKS5 bawaan sesuai [panduan mulai](QUICK_START.md#3-atur-dan-verifikasi-1browser-secara-manual). Buka halaman cek IP seperti `https://api.ipify.org/` dari tiap profil. | M1 menunjukkan IP vpn01 dan M2 menunjukkan IP vpn02. Hasil keduanya berbeda. |
| Dari tiap profil, gunakan halaman cek DNS dan WebRTC atau endpoint uji milikmu. Pakai nama domain baru agar DNS tidak diambil dari cache. Periksa juga tujuan IPv6 dan UDP/QUIC. Amati koneksi 1Browser pada antarmuka fisik selama uji. | DNS mengikuti resolver VPN, tanpa kueri browser langsung lewat host. IP internet asli tidak muncul lewat WebRTC atau IPv6. Trafik browser UDP/QUIC tidak keluar langsung. Halaman dapat memakai TCP jika QUIC tidak tersedia lewat SOCKS5. |
| Hentikan proxy M1 dengan `vpn proxy stop vpn01` saat tunnelnya masih aktif. Coba halaman baru dan aliran lama. Pulihkan dengan `vpn proxy start vpn01`. Ulangi untuk M2. | Sesi yang terdampak berhenti dan halaman baru gagal. Profil sebelah tetap berjalan. Setelah pulih, IP masih cocok dengan profil yang dipakai. |
| Di PC uji, turunkan antarmuka tunnel satu profil dengan proxy tetap menyala. Ganti nama antarmuka sesuai nama profil, misalnya `sudo ip -n vpm-vpn01 link set dev vpm-vpn01 down`. Uji halaman baru dan aliran lama. Pulihkan lewat `vpn restart vpn01`, lalu ulangi untuk M2. | SOCKS5 gagal meneruskan trafik profil yang putus. Permintaan tidak keluar lewat IP asli. Profil sebelah tetap berfungsi. |
| Tutup terminal, mulai ulang browser, lalu uji kembali. Ganti konfigurasi satu profil dengan `vpn replace` dan bandingkan ulang IP. | Koneksi yang dikelola systemd bertahan saat terminal ditutup. Nama profil dan port tetap setelah ganti konfigurasi, dan profil lain tetap berjalan. |
| Dari perangkat lain di LAN yang kamu kelola, coba sambung ke IP LAN komputer pada kedua port proxy. Ulangi lewat Tailscale bila dipakai. | Kedua koneksi ditolak atau tidak dapat tersambung. Browser di komputer yang menjalankan VPN Manager dapat memakai alamat loopback. |

Catat tanggal, versi 1Browser, pengaturan proxy, tahap yang lulus, dan ringkasan paket yang terlihat. Jika muncul trafik browser langsung, tandai integrasi browser belum lulus dan simpan bukti yang sudah disamarkan. Gunakan hasil uji browser ini sebagai syarat sebelum mulai memakai profil untuk pekerjaan yang memerlukan isolasi.

## Tahap 1E · Tampilan terminal

54 tes unit lulus, termasuk delapan tes tampilan. Uji mencakup lebar 32–120 kolom, alamat proxy lengkap, warna, keluaran JSON, peringatan, detail dan urutan waktu log. Uji installer menjalankan `vpn doctor --no-color` dari pemasangan sementara. Tes WireGuard terisolasi, Ruff dan sintaks Bash lulus. Log vpn01 diperiksa dari journal PC tanpa memutus layanan.

Pada 22 Desember 2026, pengguna memasang pembaruan di PC. `vpn status` menampilkan dua profil online, DNS OK dan IP berbeda. `vpn proxy list` menampilkan alamat SOCKS5 lengkap di port 1081 dan 1082. `vpn logs vpn01` menampilkan 12 kejadian berurutan dari waktu terlama ke terbaru. Pemeriksaan IPv4 host tidak diminta. Bukti PC ini mencakup tampilan ringkas. Mode `--verbose` dan `--json` sudah diuji otomatis.

## Tahap 2A

67 tes unit lulus, termasuk 13 tes pemulihan dengan systemd tiruan dan perubahan ID boot simulasi. Ruff, sintaks Bash, pemasangan dua kali di lingkungan terisolasi dan validasi unit dengan systemd-analyze verify lulus. Tes regresi membuktikan installer lama mengaktifkan layanan boot secara otomatis di lingkungan sementara. Setelah perbaikan, dua pemasangan tidak mengaktifkan layanan boot baru. Tes hanya mengizinkan pemuatan ulang definisi unit.

Tidak ada uji reboot di Tahap 2A. Sebelum aktivasi jaringan nyata, uji timer di VM terpisah dengan mengikuti [panduan lokal](QUICK_START.md#5-pemulihan-lokal-tahap-2a). Tutup CLI dan pastikan kondisi awal kembali setelah batas waktu. Ulangi dengan konfirmasi dan pastikan perubahan bertahan. Pengujian boot digabung dengan uji perlindungan sistem saat fitur siap. Jangan gunakan PC kerja atau VPS aktif.

## Tahap 2B.1

78 tes unit lulus, termasuk 11 tes pratinjau dengan profil WireGuard, keluaran perintah, dan kondisi jaringan tiruan. Tes mencakup teks, JSON v1, IPv6, Docker bridge, jalur SSH dan Tailscale, konflik rute atau penanda, akses pemilik, serta informasi yang gagal dibaca. Tes membatasi perintah ke daftar pembacaan lokal dan memeriksa penolakan penulisan berkas atau koneksi selama pratinjau. Bukti tahap ini berasal dari pengujian otomatis dengan data tiruan.


## Tahap 2B.2

86 tes unit lulus. Tes transaksi memakai systemd dan waktu tiruan untuk membuktikan urutan timer sebelum guard dan routing, rollback saat aktivasi gagal, kedaluwarsa, konfirmasi, dan percobaan ulang apabila pemulihan gagal. Kasus exit node Tailscale ditolak. Tes juga memeriksa penggunaan alamat endpoint terakhir saat DNS proxy tertahan.

`bash tests/integration/run-isolated.sh main` lulus di namespace Linux terisolasi. WireGuard dan nftables berjalan di kernel dengan tiga peer lokal, satu klien bridge, dan dua proxy SOCKS5. DNS dan HTTPS memakai server lokal. Aturan mesh Tailscale nyata di kernel memakai antarmuka tiruan. DNS per-link dan timer systemd memakai mock. Tes mencakup hostname, trafik host dan bridge, blokir IPv6, putus manual, peer diam, sesi lama dan baru, rute mesh, rollback, penyambungan ulang, serta pelepasan setelah konfirmasi. Snapshot rute, aturan routing, DNS lab, dan firewall cocok setelah pemulihan. Regresi dua proxy lewat `bash tests/integration/run-isolated.sh`, Ruff, sintaks Bash, dan validasi sintaks unit lulus.

### VM Ubuntu Server 24.04

**Lulus** · [GitHub Actions di commit 6c42008](https://github.com/milyarderpro/vpnku/actions/runs/51052464892) menggunakan QEMU dengan akselerasi KVM. Workflow `Ubuntu boot and recovery` dipicu oleh perubahan kode atau tes pada PR `test/ubuntu-boot` ke `test/stage-2c-integration`. Pemicu manual tersedia setelah workflow masuk ke branch default. Gunakan runner sementara. Skrip `tests/vm/` memasang paket, mengaktifkan layanan dan melakukan reboot khusus di VM lab. Jangan menjalankan skrip tamu di mesin kerja.

Setelah persiapan image Ubuntu, VM dipasang ke TAP di namespace tanpa rute keluar. Peer WireGuard, server DNS dan HTTPS memakai data sintetis. Pemantau di luar VM mendeteksi paket IPv4 ke tujuan lab dan DNS biasa port 53. Sebelum aktivasi dan setelah pemulihan, pemantau melihat paket host dan kontainer dengan ukuran berbeda. Saat perlindungan diuji, tidak ada paket uji langsung yang terdeteksi dan tidak ada paket tangkapan yang dibuang.

- Koneksi SSH baru dari LAN lab, kueri melalui systemd-resolved dan HTTPS lewat tunnel berhasil. Host serta kontainer Docker bridge mencapai tujuan lewat VPN dan terblokir saat tunnel turun, termasuk setelah restart Docker pada kedua kondisi.
- Setelah reboot, guard aktif sebelum systemd-networkd. Uji berikutnya merusak sementara isi `main.json` di VM. Worker boot gagal, networkd tidak aktif, rute default tidak tersedia dan trafik uji host serta bridge terblokir. Shell serial lokal dengan login otomatis tetap berfungsi untuk mengembalikan berkas. Guard aktif kembali setelah reboot berikutnya.
- Pada aktivasi tanpa konfirmasi, CLI dan sesi SSH pemanggil berakhir. Timer 180 detik masih aktif pada pemeriksaan setelah 165 detik. Jurnal systemd mencatat pemulihan untuk ID transaksi yang sama. Berkas status dan jurnal transaksi hilang, tabel guard dilepas dan jalur host serta kontainer pulih.
- [Uji awal](https://github.com/milyarderpro/vpnku/actions/runs/51052099438) menemukan penolakan `Invalid flags parameter`. Kueri record A sudah mengabaikan domain pencarian. Opsi `--search=no` yang ditolak systemd 255 dihapus. Pemilihan antarmuka, protokol DNS dan kueri tanpa cache tetap wajib. Seluruh 110 tes unit lulus di Cloud.

Bukti ini terbatas pada Ubuntu Server dengan systemd-networkd dan trafik uji lab. Desktop, NetworkManager, Wayland dan Tailscale nyata masih tertunda. Uji timer di sini tidak mencakup reboot di tengah transaksi yang belum dikonfirmasi.

### Perbaikan audit 2B.2

96 tes unit lulus dengan Python 3.12 tanpa sudo. Regresi pada kode acuan menunjukkan isolasi darurat, IP host salinan, serta perubahan aturan dengan jumlah sama yang lolos pemeriksaan. Tes baru mencakup dependensi boot, IP cocok, berbeda dan gagal, CLI dan JSON v1, perubahan urutan, port DNS, verdict, aturan bridge dan tabel nonaktif. Perubahan handle, penghitung dan urutan anggota set tidak mengubah hasil.

Aturan pembanding berasal dari konfigurasi guard dan indeks tunnel yang diharapkan. Setiap verifikasi memakai nftables di namespace jaringan sementara untuk menghasilkan JSON numerik dengan versi nft dan kernel yang sama. Kegagalan membaca atau membuat pembanding membuat status tidak terverifikasi.

Sintaks Bash lulus. Di direktori sementara, `systemctl --root` membuat tautan dependensi yang diharapkan. Potongan migrasi installer diuji terpisah untuk instalasi pasif, guard lama dan pengulangan migrasi. Tidak ada layanan host yang diaktifkan.

**Lulus di [GitHub Actions Ubuntu 24.04](https://github.com/milyarderpro/vpnku/actions/runs/51046259580)** · Workflow `VPN integration` menjalankan `check-installer.sh` dan `run-isolated.sh main` dari salinan sementara dengan mount dan jaringan terisolasi. Pemicu otomatis awal berlaku pada PR dari `test/stage-2c-integration` ke `feat/stage-2c` di repo ini. Pemicu manual tersedia setelah workflow masuk ke branch default.

Uji awal menemukan nftables menampilkan nama antarmuka untuk `iif` dan `oif` di lab, sedangkan namespace pembanding menampilkan indeks. Perbaikan mencocokkan nama dan indeks kernel sebelum membandingkan aturan. Tes regresi menolak nama, indeks dan jenis pencocokan yang salah. Seluruh 109 tes unit lulus di Cloud.

Pemasangan ulang mempertahankan data, izin dan snapshot jaringan. Uji VPN utama memeriksa IP host, DNS lab, blokir IPv6, bridge dan sesi saat tunnel putus. Mengganti aturan bridge dengan drop membuat pemeriksaan kesiapan gagal sesuai harapan. Rollback dan pelepasan perlindungan mengembalikan snapshot awal. Timer dan resolver systemd masih disimulasikan.

## Tahap 2C

Kedua workflow juga berjalan untuk perubahan kode atau tes pada PR `fix/audit-2b2-2c` ke `test/ubuntu-boot` di repositori ini.

**Unit di Cloud** · 116 lulus, 0 gagal dengan Python 3.12 dan Rich di virtualenv sementara setelah audit 2B.2–2C. Tes mencakup CLI dan JSON v1, ID dan persistensi, konflik serta batas agregat, penerapan, konfirmasi dan rollback, pemilihan DNS, izin proses, dua cara peluncuran, pencabutan, pemisahan rute dan perubahan aturan nftables dengan jumlah tetap. Pengujian ini memakai data lokal dan mock. Ruff melaporkan TRY004 pada pemeriksaan referensi nftables yang juga ada di base `bc0b11f`.

**Regresi audit** · Sebelum perbaikan, sembilan kasus gagal dalam tes terarah. Setelah perbaikan, 42 tes terarah lulus. Rollback tidak boleh menghidupkan lagi tujuan saat aturan lain diubah. Pengukuran IP host memeriksa ulang status dengan kunci pemulihan. Pratinjau menolak konflik tujuan yang sudah diketahui. Tes juga memeriksa prioritas LAN dan pembatalan peluncuran bila DNS atau HTTPS gagal.

**Integrasi** · [Installer dan lab kernel](https://github.com/milyarderpro/vpnku/actions/runs/51060609813) lulus pada `0259cee`.

- [x] Lab kernel menguji veth, DNS dan HTTPS lokal untuk namespace aplikasi dengan peluncuran desktop tiruan. Tujuan IP diuji saat utama aktif dan subnet saat utama mati. Host, bridge dan dua SOCKS5 mengakses tujuan yang sama. Sesi lama diperiksa setelah pencabutan.
- [x] Installer terisolasi dan migrasi unit lulus dengan `daemon-reload` tiruan.
- [x] [VM Ubuntu Server 24.04 pada `0259cee`](https://github.com/milyarderpro/vpnku/actions/runs/51060609914) mempertahankan SSH saat subnet Direct mencakup LAN. Saat Docker memblokir forwarding, pemeriksaan DNS gagal dan peluncuran dibatalkan. Setelah lab mengizinkan jalur tersebut, DNS dan HTTPS mencapai layanan lokal di sisi fisik VM. Layanan systemd berjalan dengan UID pengguna dan namespace dibersihkan setelah pencabutan. Tes mengganti prasyarat desktop dan program grafis dengan data uji dan `sleep`. Uji boot, kegagalan guard, restart Docker dan timer 180 detik lulus setelah aturan Direct dihapus.
- [ ] Di VM Ubuntu yang disetujui, uji aplikasi native dengan UID pemilik, penolakan proses lama, resolver terpisah, IPv6, SSH, Tailscale, Docker, putus-sambung, pencabutan sesi dan pembersihan. Uji timer systemd, interupsi CLI, boot dan rollback dengan konfigurasi Direct. Pastikan perubahan tujuan atau verdict nftables membuat perlindungan tidak terverifikasi.

Bukti lab belum mencakup desktop nyata. Aktivasi di mesin kerja masih menunggu verifikasi VM.

### Audit final 2B.2 dan 2C

- **F1** · Regresi mock memeriksa penolakan yang sama pada pratinjau dan aktivasi serta pembersihan routing saat tabel hilang. VM menguji reload layanan firewall Ubuntu, kegagalan boot dengan akses konsol, pemblokiran rute default saat tabel hilang, dan pelepasan tanpa menghapus tabel pihak lain. Pengaman rute default melengkapi guard nftables. Penyuntingan ruleset secara global saat VPN aktif berada di luar konfigurasi yang didukung.
- **F2** · Regresi mock menjalankan rollback di tengah pengukuran profil lain. `status` dan `check --duplicates` mengembalikan kode sibuk 4 tanpa laporan lama. Jalur `status --host-ip` tetap diperiksa.
- **F3** · VM menguji dua restart dengan tunnel aktif dan restart saat tunnel turun. Probe lama dan baru memiliki assertion masing-masing. Mapping conntrack dan pemantauan TAP memeriksa jalur baru melalui VPN dan ketiadaan paket uji langsung. Kegagalan mencetak status systemd, jurnal Docker dan containerd, rute, dan mapping ICMP.

Workflow yang sama menguji PR #5 dengan base stack saat ini. Pemicu PR juga menerima pasangan branch ini dengan base `main` setelah peninjauan. Lihat [Checks pada PR #5](https://github.com/milyarderpro/vpnku/pull/5/checks) untuk hasil kandidat terbaru.

122 tes unit lulus secara lokal. Regresi F2 gagal sebelum perbaikan dengan kode keluar 0. [Percobaan VM awal di `97ab183`](https://github.com/milyarderpro/vpnku/actions/runs/51082080913) lulus sampai penolakan nftables, lalu berhenti karena Docker 29 menghapus kolom IP lama. Fixture sekarang membaca IP dari jaringan bridge dan mempertahankan batas bawaan tiga kali start per menit.

Di [VM pada `a957e52`](https://github.com/milyarderpro/vpnku/actions/runs/51082849549),
probe ke ID lama gagal menerima balasan dan kernel menghapus mapping MASQUERADE fisik.
Uji berikutnya menuntut probe lama terblokir saat masih memakai mapping fisik.
Jika mapping telah hilang, probe harus berhasil memakai alamat tunnel. TAP tetap harus
mendeteksi nol paket uji langsung pada kedua kondisi.

Di [VM pada `e57a392`](https://github.com/milyarderpro/vpnku/actions/runs/51084053940),
ketiga restart Docker, probe lama dan baru, serta kegagalan boot dengan konsol lokal lulus.
Uji penghapusan tabel menemukan bahwa networkd membersihkan aturan routing cadangan
saat mulai. Aturan cadangan dan Direct sekarang memakai protokol yang dipertahankan
networkd. Pelepasan tetap mencocokkan selector dan prioritas milik VPN Manager.

#### Tindak lanjut review independen

- **R1** · Installer terisolasi menguji upgrade konfigurasi lama dengan unit nftables disabled/inactive dan dengan mask permanen. Tes memeriksa isi file lama dan memastikan penolakan terjadi sebelum reload unit.
- **R2** · Mock menguji penolakan rute publik non-default dan pelepasan aturan lama. VM menambah rute publik via uplink setelah proteksi aktif, menghapus tabel guard saat tunnel turun, lalu menguji host dan Docker. Rute lab harus tetap ada setelah pelepasan. Jalur LAN dipatok ke antarmuka yang disetujui.
- **R3** · Kontainer khusus mengirim probe boot dengan ID terpisah. Penghitung paket pada VM harus bertambah sebelum pemeriksaan lewat SSH. TAP memantau kebocoran sejak reboot.

Hasil untuk commit terbaru tersedia di [Checks PR #5](https://github.com/milyarderpro/vpnku/pull/5/checks).

Rute LAN terikat antarmuka dipasang setelah jaringan siap. Guard firewall dan rute
pembuangan sudah berlaku lebih awal, sebelum pengelola jaringan dimulai.

#### Regresi DNS, gateway, Docker dan UFW

[Uji VM awal](https://github.com/milyarderpro/vpnku/actions/runs/51229991666) menemukan
bahwa soket IPv4 yang terikat ke uplink masih dapat mengirim setelah rule `unreachable`.
Kernel dapat membentuk rute langsung ke link tersebut setelah lookup gagal.
Rule routing DNS kini berhenti sebelum pengecualian LAN dan Direct. Tabel nftables
`vpn_manager_dns` memeriksa jalur keluaran dan tetap berlaku saat tabel
`vpn_manager_main` hilang. Trafik terusan dari namespace Direct mengikuti aturan
forwarding yang sudah ada.

Kandidat kode `add2e54` lulus 131 tes unit tanpa sudo. Kedua workflow
menguji checkout gabungan `921f5bc` dengan isi yang identik dengan kandidat.
[VPN integration](https://github.com/milyarderpro/vpnku/actions/runs/51231529800) ·
[Ubuntu boot and recovery](https://github.com/milyarderpro/vpnku/actions/runs/51231529817)

- **DNS** · Resolver LAN menjawab kueri IPv4 yang diikat ke uplink pada kontrol positif.
  Saat tunnel turun dan tabel guard utama dihapus, percobaan kirim kueri yang sama
  ditolak oleh firewall keluaran. TAP melihat nol paket DNS dan nol paket tangkapan
  yang dibuang. DNS lewat WireGuard dan DNS Direct aplikasi lulus.
- **Gateway** · VM menolak gateway publik di preview dan apply, lalu memakai gateway
  privat statis untuk aktivasi, akses SSH LAN, boot dan rollback timer. Installer
  terisolasi menolak upgrade yang memakai gateway publik. Hash berkas instalasi,
  tautan unit dan snapshot jaringan tetap cocok. Upgrade dengan gateway privat
  mempertahankan konfigurasi lama dan memperbarui dependensi guard.
- **Docker** · Kontainer pada bridge baru berhasil membuat pemetaan NAT tunnel
  tetapi kehilangan konektivitas karena rute balik belum ada. TAP melihat nol
  paket uji langsung saat tunnel aktif, saat turun dan saat tabel guard utama hilang
  dengan tunnel turun. Setelah pelepasan, probe bridge baru kembali berhasil
  lewat jalur fisik. Docker bridge standar, conntrack, restart dan probe boot lulus.
- **Firewall** · UFW dengan backend iptables-nft lulus reload, SSH LAN, boot dan
  rollback 180 detik dengan nftables.service yang di-mask permanen secara manual.
  Kondisi UFW aktif dengan unit nftables disabled/inactive ditolak. Lab membuktikan
  reload nftables menghapus tabel uji dan guard menahan boot jaringan jika unit
  itu aktif. Setelah melepas proteksi, unmask manual mengembalikan disabled/inactive
  dengan UFW tetap aktif dan login SSH baru berhasil.

Uji lab memakai Ubuntu Server dengan systemd-networkd dan systemd-resolved.
Validasi Tailscale nyata untuk SSH/XRDP, jenis sesi XFCE dan kesiapan VPS produksi
tetap masuk Tahap 3.

## Tahap 3

Hasil akhir [PR #6](https://github.com/milyarderpro/vpnku/pull/6) pada `8ec7b21` menggantikan hasil sementara `737f7ad`. Review lokal mengonfirmasi 141 tes unit, sintaks Bash dan pemeriksaan diff lulus.

- [VPN integration](https://github.com/milyarderpro/vpnku/actions/runs/51247785304) lulus untuk installer, upgrade, pencopotan, dua proxy, Direct IP dan subnet, DNS, kill switch dan rollback kernel.
- [Ubuntu boot and recovery](https://github.com/milyarderpro/vpnku/actions/runs/51247785314) lulus di VM Ubuntu 24.04. Cakupan meliputi autostart, sambung ulang, boot tanpa endpoint, rollback 180 detik, reboot saat transaksi tertunda dan pelepasan lewat konsol.
- Lab memakai TUN untuk meniru rute dan penanda Tailscale. Beberapa pemeriksaan XRDP hanya membuka koneksi TCP ke port 3389. Peluncur Direct diuji memakai `xmessage` dalam sesi XFCE/X11 melalui XRDP. Bukti tersebut belum mencakup login penuh pada setiap kondisi atau aplikasi target pengguna.

### Firewall UFW PR #7

Pada `8f2bfd4`, integrasi kernel dan kedua skenario VM Ubuntu 24.04 lulus. Keduanya menguji penolakan unit nftables yang masih bisa dijalankan, mask permanen manual, boot, rollback dan pemulihan kondisi firewall awal. [Integrasi kernel](https://github.com/milyarderpro/vpnku/actions/runs/51275100749) · [UFW aktif dan nonaktif](https://github.com/milyarderpro/vpnku/actions/runs/51275100884)

Pada matriks UFW nonaktif, lab sekarang memakai dua proses `tailscaled` 1.106.6 dengan Headscale 0.29.9 dan DERP lokal di jaringan terisolasi. Periksa jalur pada keluaran `tailscale ping`. Login XRDP tambahan memakai akun XFCE sementara agar sesi pemilik tetap terbuka. Matriks UFW aktif tetap memakai simulasi. Hasil lab tidak membuktikan akses melalui akun dan jaringan Tailscale pengguna.

### Chrome Direct PR #8

Pada `4c33f92`, 144 tes unit, integrasi kernel dan kedua job VM lulus. Chrome Stable `159.0.8154.112` dipasang lewat repositori APT resmi Google dengan kunci yang diperiksa, lalu diuji sebagai pemilik dalam sesi XFCE/X11 melalui XRDP. [Integrasi](https://github.com/milyarderpro/vpnku/actions/runs/51303426719) · [VM](https://github.com/milyarderpro/vpnku/actions/runs/51303426717)

- UFW nonaktif, Docker tanpa kontainer berjalan, backend `nf_tables`, `FORWARD DROP` dan urutan `DOCKER-USER` kosong, `DOCKER-FORWARD`, lalu `ts-forward` cocok dengan laporan VPS. Peluncuran ditolak sebelum Chrome berjalan. TAP fisik tidak melihat paket DNS atau HTTPS uji.
- Dengan izin sementara di VM untuk veth dan peer Direct `198.18.255.250/32` menuju uplink, serta paket balik yang sudah tercatat, Chrome Direct tampil dengan IP jalur fisik lab `9.9.9.9`. Chrome biasa tampil dengan IP VPN utama lab `8.8.4.4`, termasuk saat kedua browser berjalan bersamaan. TAP melihat kueri DNS dari Chrome Direct pada uplink. Alamat yang ditampilkan adalah nilai uji dari layanan HTTPS terisolasi di tiap jalur.
- Setelah VPN utama diputus, kill switch memblokir tes HTTPS dari host. Chrome Direct masih tampil melalui uplink dan kedua SOCKS5 tetap melaporkan IP masing-masing. Sesi SSH dan XRDP yang ada tetap tersedia dan login baru melalui mesh Tailscale lab lulus.
- Chrome berjalan dengan UID pemilik, resolver sendiri dan sandbox renderer. Peluncuran sekali jalan mempertahankan preferensi profil biasa. Penutupan, penonaktifan dan penghapusan aturan membersihkan profil sementara dan namespace. Cleanup Chrome tercatat 0,0–0,3 detik setelah langkah penutupan atau pencabutan. Uji UFW aktif memakai `xmessage` dan mencatat cleanup dalam 1 detik setelah layanan terlihat berhenti.
- Pengelola VPN tetap menghormati kebijakan forwarding eksternal. Izin lab dibuang setelah uji. Izin untuk kebijakan VPS target perlu review terpisah. [Log Chrome dan Tailscale](https://github.com/milyarderpro/vpnku/actions/runs/51303426717/job/158483990637) · [Log UFW aktif](https://github.com/milyarderpro/vpnku/actions/runs/51303426717/job/158483991125)

#### Forwarding otomatis Chrome Direct

Kandidat `67a774a` lulus 148 tes unit, integrasi kernel dan kedua job VM UFW. Mode UFW nonaktif memulai skenario Chrome dengan Docker tanpa kontainer aktif, `FORWARD DROP` dan urutan `DOCKER-USER`, `DOCKER-FORWARD`, lalu `ts-forward`. [Integrasi](https://github.com/milyarderpro/vpnku/actions/runs/51310803538) · [VM](https://github.com/milyarderpro/vpnku/actions/runs/51310803489)

- VPN Manager memasang dua aturan sementara yang cocok dengan veth sesi, peer IPv4 `/32` dan uplink. Uji memeriksa arah balik `ESTABLISHED,RELATED`, lalu membandingkan kebijakan `FORWARD DROP` dan chain Docker sebelum dan sesudah pengujian. Skenario Chrome yang berhasil hanya memakai izin dari VPN Manager.
- Chrome 159.0.8154.112 tampil lewat Direct pada IP fisik lab `9.9.9.9`. Chrome biasa tampil pada IP VPN utama lab `8.8.4.4`. TAP mengamati DNS Chrome Direct. Kedua SOCKS5 mempertahankan IP masing-masing, termasuk saat kill switch memblokir trafik host. Sesi SSH dan XRDP bertahan dan login XRDP baru lewat Tailscale lulus saat Chrome Direct aktif.
- DROP pada tabel nftables terpisah memblokir probe. TAP mencatat nol paket uji DNS dan HTTPS. Kedua izin sementara terhapus setelah peluncuran gagal.
- Penutupan normal, pencabutan aturan dan penghentian paksa proses Chrome menghapus aturan, namespace dan profil sementara. Setelah worker cleanup sengaja diblokir di VM, peluncuran berikutnya menghapus aturan sesi lama sebelum membuat sesi baru. Jurnal di disk juga menyediakan catatan untuk pemulihan saat boot. [Log Chrome dan pemulihan](https://github.com/milyarderpro/vpnku/actions/runs/51310803489/job/158509158400)

## Verifikasi VPS uji

Gunakan hanya VPS uji terpisah yang disetujui. Gunakan akun dan profil uji. Jangan menyimpan kredensial, alamat publik atau kunci dalam laporan. Jangan membuka port admin publik.

1. **Pastikan akses cadangan.** Dari konsol provider yang tidak bergantung pada Tailscale, buktikan login dan akses admin. Jika tidak tersedia, berhenti sebelum mengubah jaringan.
2. **Cocokkan kondisi awal.** Gunakan gateway privat statis, networkd, resolved, UFW inactive dan backend iptables-nft seperti target. Buka SSH dan desktop Remmina melalui IP Tailscale. Di terminal XFCE jalankan `echo "$XDG_SESSION_TYPE $DISPLAY"`. Catat jenis sesi. Untuk uji tambahan mesh tanpa akun pribadi, gunakan dua node dengan `tailscaled` nyata dan Headscale di lab terisolasi. Cocokkan versi Tailscale, rute dan mode firewall dengan target. Catat apakah jalurnya langsung atau relay. Bukti Headscale berlaku untuk jalur yang diuji.
3. **Periksa kesiapan.** Jika pratinjau masih menolak atau jalur pemulihan belum terbukti, berhenti. [Persiapan dan pemeriksaan baca-saja](QUICK_START.md#persiapan-vps-dari-konsol)
4. **Uji pemulihan dahulu.** Ikuti [aktivasi di lab](QUICK_START.md#aktivasi-dan-pemulihan-di-vm-uji) dengan profil uji. Pada percobaan pertama, biarkan timer 180 detik memulihkan kondisi awal tanpa konfirmasi. Pastikan SSH dan XRDP bisa login lagi. Pemulihan dapat mengembalikan IP asli.
5. **Uji akses dengan Tailscale nyata.** Ulangi aktivasi. Pastikan sesi lama tetap responsif, buka koneksi SSH baru tanpa memakai ulang koneksi lama dan lakukan autentikasi XRDP baru sebelum konfirmasi. Jika satu gagal atau waktu tidak cukup, jangan konfirmasi. Gunakan [pemulihan lewat konsol](QUICK_START.md#9-pencopotan-dan-pemulihan-tanpa-internet).
6. **Sesudah konfirmasi**, ulangi pemeriksaan sesi lama dan login baru saat tunnel diputus dan disambungkan kembali di lingkungan uji. Pastikan akses umum tetap terblokir selama putus, kedua proxy terisolasi dan Direct bekerja untuk aplikasi yang didukung. Setelah boot uji yang disetujui, periksa login baru untuk kedua jalur. Pengujian 1Browser hanya oleh pengguna.

Catat commit, kondisi, hasil SSH, XRDP, perlindungan dan pemulihan. Centang hanya hasil yang terbukti di [plan](IMPLEMENTATION_PLAN.md). Aktivasi produksi memerlukan persetujuan terpisah.

## Diagnosis baca-saja akses admin publik

Cocokkan port publik ke port internal di panel provider. Jalankan blok ini dari sesi SSH yang sudah aman. Jika `tcpdump` tersedia, coba satu koneksi publik per layanan dari klien yang sedang diperiksa selama jendela pengamatan. Isi port lokal yang tertera di panel dan pakai `0` untuk layanan yang pemetaannya belum diketahui.

```bash
(
    echo 'Listener SSH/XRDP'
    sudo ss -H -lntp | awk '/sshd|xrdp/'
    systemctl show ssh.socket -p Listen -p ActiveState
    echo 'Rute IPv4 dan kebijakan firewall'
    ip -4 route show table main default
    ip -4 rule show
    sudo nft list tables
    sudo iptables -S INPUT
    read -rp 'IPv4 sumber klien, atau Enter untuk lewati: ' client
    if [[ $client =~ ^[0-9]+(\.[0-9]+){3}$ ]]; then ip -4 route get "$client"; fi
    command -v tcpdump >/dev/null || exit 0
    read -rp 'Port lokal SSH dan XRDP (0 jika belum diketahui): ' ssh_port rdp_port
    [[ $ssh_port =~ ^[0-9]{1,5}$ && $rdp_port =~ ^[0-9]{1,5}$ ]] || exit 0
    (( 10#$ssh_port <= 65535 && 10#$rdp_port <= 65535 )) || exit 0
    (( 10#$ssh_port || 10#$rdp_port )) || exit 0
    echo 'Coba koneksi sekarang. Pengamatan berhenti setelah 25 detik.'
    sudo timeout 25 tcpdump -ni any -p -c 12 -s 96 \
        "ip and (tcp port $ssh_port or tcp port $rdp_port) and tcp[tcpflags] & tcp-syn != 0"
)
```

`ip route get` menunjukkan jalur trafik biasa. Gunakan waktu percobaan dan SYN-ACK pada tangkapan untuk menentukan jalur balasan admin. SYN yang tidak terlihat pada uplink mengarahkan pemeriksaan ke pemetaan atau filter di hulu. Jika SYN terlihat, cocokkan alamat sumber, tujuan dan port dengan pemetaan, listener serta aturan input. SYN-ACK lewat `vpmmain0` menunjukkan jalur balasan mengikuti VPN. SYN-ACK keluar lewat uplink mengarahkan pemeriksaan ke NAT balik atau filter di hulu. Cukup catat port, arah, antarmuka dan hasil. Samarkan alamat publik di laporan.

## F08 · Salinan XFCE

Pada basis 8c38108, uji lokal dengan HOME sementara dan aplikasi uji membuktikan bahwa `gio launch` tetap menjalankan perintah asli salinan Desktop setelah menu dialihkan. Setelah perubahan, 160 tes unit lulus dengan Python 3.12, termasuk tiga tes salinan. Tes ini memerlukan metadata kepemilikan sistem yang benar untuk `/usr/bin/true`.

Di VM Ubuntu 24.04 dengan UFW nonaktif, `tests/vm/chrome_probe.py` memeriksa entri menu melalui `gtk-launch`, dua salinan Desktop melalui `gio launch` dan klik panel XFCE melalui X11. Bandingkan IP fisik simulasi 9.9.9.9 dengan VPN utama 8.8.4.4 serta SOCKS5 8.8.8.8 dan 1.1.1.1. Periksa DNS, namespace, sandbox renderer, pemulihan berkas, penolakan proses lama dan cleanup. Tes installer membandingkan isi aturan aktif dan nonaktif sebelum dan setelah upgrade. Hasil CI harus cocok dengan commit PR.

## Paket rilis stabil

Pastikan `scripts/release-files.txt` mencantumkan semua file paket selain daftar itu sendiri. Sesuaikan saat menambah atau menghapus file dan jalankan tes unit. Siapkan ZIP dari commit rilis yang sudah lulus CI. Dari checkout bersih commit tersebut, jalankan perintah berikut.

```bash
git archive --format=zip -o vpn-manager.zip HEAD docs/install.sh scripts src systemd
python3 tests/integration/check_release_package.py vpn-manager.zip
```

Unggah sebagai aset `vpn-manager.zip` ke draf GitHub Release bertag `vX.Y.Z`. Cocokkan digest SHA-256 GitHub dengan `sha256sum vpn-manager.zip` sebelum publikasi. Jangan mengganti aset rilis yang sudah tayang. Gunakan versi baru. SHA-256 memeriksa kesesuaian unduhan dengan metadata GitHub. Kepercayaan terhadap penerbit dan skrip awal tetap diperlukan.

Tes unit memakai respons simulasi. VM Ubuntu membuat ZIP dari commit kandidat dan mengganti curl hanya di namespace pengujian selama instalasi dan update. Setelah penerbitan, verifikasi URL Pages dan unduhan aset sebenarnya di Ubuntu terisolasi.

Untuk v1.1.0, workflow **Release candidate** membangun ZIP dari SHA kepala draft PR. Job `fresh` menjalankan perintah instalasi satu baris dan menyimpan ZIP beserta SHA-256 setelah tes lulus. Job `upgrade` mulai dari ZIP resmi v1.0.0 yang digest-nya cocok dengan metadata GitHub. Tes membuat profil dan key sintetis, memeriksa migrasi serta mengulang `vpn update`. Kedua job memakai runner Ubuntu 24.04 terpisah dengan systemd asli, dependensi yang sudah dipasang, dan namespace jaringan privat. Respons unduhan kandidat disimulasikan. Uji VPN utama memeriksa konfigurasi yang tersimpan dan snapshot jaringan. Bukti boot dan VPN utama aktif memakai hasil sebelumnya di [Tahap 5](IMPLEMENTATION_PLAN.md#tahap-5--akses-admin-publik).

**Lulus pada `25ab464`.** Instalasi baru memverifikasi versi, manifest terpasang, unit systemd dan bawaan Automatic tanpa mengaktifkan VPN utama. Upgrade mempertahankan kedua profil dan key sintetisnya, port SOCKS5, konfigurasi VPN utama, dua timer autostart, aturan Exclude aplikasi/IP/subnet, serta Public Access Disabled tanpa izin tambahan. Upgrade ulang mempertahankan hasil migrasi. Snapshot rute, DNS, firewall dan status unit tetap cocok. [Paket dan instalasi](https://github.com/milyarderpro/vpnku/actions/runs/51763258895) · [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51763258968)

## Tahap 6A

- Unit memakai key uji untuk memeriksa impor otomatis, file tanpa key, pemilihan key tersimpan, input tersembunyi, pembatalan, JSON v1, deteksi berdasarkan public key klien, rename, dan referensi profil atau pemulihan. Uji kegagalan tulis memeriksa bahwa impor dan migrasi bisa dicoba ulang.
- Workflow VPN integration memeriksa migrasi installer, izin root, pengulangan upgrade, port SOCKS5, autostart, VPN utama, Exclude dan Public Access. Lab kernel menguji penolakan key yang sama dari arah VPN utama dan profil tambahan, dengan snapshot jaringan dan profil lain tetap aktif. Gunakan bukti boot Tahap 5C untuk jalur boot dan pemulihan yang sama. [Bukti Tahap 5C](IMPLEMENTATION_PLAN.md#5c--balasan-publik-otomatis)

## Tahap 6B

- Tes unit mencakup pilihan key, perubahan online dan offline, pembatalan, verifikasi rollback, dan perlindungan kedua referensi key selama pemulihan. Token konfirmasi diuji terhadap perubahan konfigurasi efektif sebelum atau sesudah pratinjau, termasuk DNS dan preshared key, serta perubahan status layanan.
- Lab kernel pada workflow VPN integration memakai peer WireGuard dan proses SOCKS5 dengan key uji. Periksa perpindahan lokasi, pergantian key pada server yang sama, rollback, dan konflik dengan profil tetangga serta VPN utama. Pemicu layanan disimulasikan untuk menguji autostart dan reconnect di namespace. Hasil lab berlaku untuk WireGuard dengan peer uji dan belum membuktikan koneksi simultan Surfshark.

## Gum pada instalasi dan pembaruan v1.1.1

- Reproduksi Cloud memakai ZIP publik v1.1.0 dengan SHA-256 `ecc05208c765ad079d78cca98a3d2e3cd980d4818651b328f8b10226425fa866`. Pada checkout paket tanpa Gum di PATH, `vpn doctor --json` tidak memuat pemeriksaan Gum. Pemilik sudah mengonfirmasi kegagalan menu dan pemulihan setelah memasang Gum manual.
- Tes unit memeriksa Gum siap, hilang, usang, keluaran invalid, timeout, fallback privat, penolakan eksekusi sebagai root, dan doctor JSON v1 tanpa Gum. Arsip resmi amd64 dan arm64 cocok dengan `checksums.txt` upstream dan berisi biner pada jalur yang diharapkan. Uji eksekusi arm64 belum dijalankan. [Rilis Gum v0.17.0](https://github.com/charmbracelet/gum/releases/tag/v0.17.0)
- Cloud lulus 295 tes unit termasuk tes PTY dengan Gum resmi 0.17.0. `wg` dari paket Debian diekstrak ke workspace untuk tes key sintetis. Ruff lint dan format, sintaks Bash, pemeriksaan diff dan validasi 66 berkas ZIP lulus.
- Kedua skenario `installer-gum` lulus pada `4d4eb49`. Instalasi bersih dan update memakai Ubuntu 24.04 amd64 GitHub-hosted dengan namespace jaringan dan mount privat. Bootstrap, ZIP v1.1.0 publik, installer kandidat, Gum resmi, systemd dan menu di PTY dijalankan sungguhan. Respons endpoint rilis, unduhan gagal dan arsip rusak memakai fixture lokal. Tes membuktikan manifest, profil, key sintetis, port, autostart, rute, DNS, firewall dan salinan Gum eksternal. [Hasil CI untuk kandidat](https://github.com/milyarderpro/vpnku/actions/runs/51773441061) · [Cek PR terbaru](https://github.com/milyarderpro/vpnku/pull/29/checks)
- Uji boot dan uji perangkat pemilik berada di luar cakupan.

## Tahap 7A · Menu Gum

- Tes unit memakai data tiruan untuk beranda sempit, posisi pilihan setelah kembali, pembatalan, kegagalan izin, kondisi sibuk, profil online dan offline, serta pencegahan hapus saat profil aktif. Tes kompatibilitas memeriksa JSON v1, penolakan root dan terminal noninteraktif, serta pesan saat Gum belum terpasang.
- Regresi Public Access membuktikan pratinjau kedaluwarsa ditolak, menu memperoleh tenggat dari jurnal, Save setelah tenggat ditolak, dan worker pemulihan bisa mengembalikan mode sendiri. Tes menu mencakup Save, Restore dan keluar tanpa keputusan.
- Gum v0.17.0 dijalankan di pseudo-terminal Cloud 80 dan 42 kolom dengan data simulasi. Navigasi, Enter, Esc, pemulihan posisi pilihan, konfirmasi Public Access, hitung mundur berjalan dan Restore diuji. [Rekaman teks beranda dan profil](GUM.md#beranda)

## Pemantauan dan log Tahap 8A

Tes pseudo-terminal di `test_menu_pty.py` memeriksa bahwa proses cepat tidak berkedip, proses lambat menampilkan beberapa bingkai, pesan tunggu muncul, dan interupsi mengembalikan kursor tanpa keluaran susulan. Tes menu memeriksa agar nama berkas, data konfigurasi dan identitas key tidak masuk indikator. Simulasi laporan memeriksa bahwa admin menunggu kunci baca dan menolak tindakan tulis melalui peran laporan.

Regresi `test_profile_wait.py` memakai kunci berkas sementara. Sebelum perbaikan, detail dan Connect langsung gagal saat kunci bentrok. Dalam uji terpisah di Cloud dengan operasi tiruan, pelepasan setelah 250 ms dan 450 ms menghasilkan satu pembacaan dan satu aktivasi masing-masing. Saat kunci ditahan 3,15 detik, Connect berhenti sekitar 3 detik tanpa memulai aktivasi. Konflik key setelah operasi dimulai tidak memicu percobaan ulang. Pemegang kunci saat insiden VPS belum diketahui.

Pada 10 dan 50 profil tiruan, satu pemeriksaan sengaja ditahan. Sebelum perubahan, 100 dari 100 percobaan mengambil kunci baca gagal di tiap skenario. Setelah perubahan, semuanya berhasil dan pemeriksaan profil lain selesai dengan delapan pekerja simulasi. Regresi ada di `test_automatic.py`. Operasi tulis tetap bisa sibuk. Jika monitor mendeteksi gangguan, pemeriksaan kedua di bawah kunci eksklusif dapat menambah waktu tunggu.

Empat bacaan jurnal tiruan masing-masing 50 ms memerlukan sekitar 203 ms berurutan dan 58 ms paralel di Cloud. `test_output.py` menguji tumpang tindih tanpa mengandalkan perbandingan waktu. Hasil ini tidak mengukur kecepatan disk VPS, menu lengkap atau kapasitas tunnel nyata.

## Ruff Tahap 8B

Pasang Ruff 0.17.8 di virtualenv pengembangan, lalu jalankan dari root repo.

```bash
python -m pip install ruff==0.17.8
ruff check .
ruff format --check .
```

Workflow Ruff menjalankan dua pemeriksaan yang sama pada PR dan push ke `main` dengan konfigurasi repo.

## Navigasi profil Tahap 8C.1

Baseline `504d0c2` dan kandidat diukur dengan Python 3.12, Rich, Gum 0.17.0 dan PTY 90×30. Ada 10 sampel per jalur untuk tiap ukuran, dari input sampai kursor Gum tujuan tampil. Startup dihitung dari peluncuran proses. p95 memakai peringkat terdekat. Semua port SOCKS5 berbeda. Backend simulasi menunggu 25 ms per panggilan admin, 2 ms per referensi profil untuk daftar key, dan 35 ms per batch empat profil untuk status. Connect mensimulasikan perubahan koneksi dan pengukuran satu profil selama 285 ms. Pengukuran tidak memakai sudo atau jaringan aktif.

| Jalur | 6 profil | 10 profil | 25 profil | 50 profil |
|---|---:|---:|---:|---:|
| Startup | 423/480 → 456/638 | 430/487 → 467/486 | 581/629 → 624/708 | 806/910 → 852/905 |
| Profil pertama | 84/104 → 92/117 | 85/92 → 84/87 | 83/89 → 85/96 | 83/107 → 89/121 |
| Profil ulang | 86/94 → 92/109 | 87/114 → 86/99 | 81/86 → 88/95 | 85/98 → 87/129 |
| Esc dari profil | 65/76 → 62/88 | 57/64 → 61/68 | 55/62 → 62/74 | 58/74 → 60/98 |
| Back dari profil | 56/70 → 64/90 | 55/74 → 59/76 | 60/95 → 59/70 | 60/68 → 64/94 |
| Diagnostics pertama | 58/65 → 60/76 | 54/64 → 55/75 | 56/60 → 58/75 | 56/60 → 59/68 |
| Diagnostics ulang | 56/71 → 61/82 | 56/62 → 55/65 | 54/65 → 60/72 | 56/65 → 62/69 |
| Private keys pertama | 97/118 → 105/142 | 106/131 → 107/118 | 137/143 → 140/150 | 190/197 → 190/200 |
| Private keys ulang | 97/113 → 104/133 | 106/133 → 107/121 | 136/143 → 141/159 | 188/218 → 195/216 |
| Refresh | 187/193 → 193/200 | 226/239 → 223/255 | 365/381 → 371/381 | 584/609 → 583/603 |
| Simpan label | 240/257 → 117/156 | 280/330 → 111/150 | 419/438 → 115/130 | 628/659 → 114/144 |
| Connect sampai hasil | 368/376 → 400/412 | 368/374 → 397/423 | 368/384 → 403/419 | 370/386 → 401/410 |
| Back dari hasil Connect | 215/235 → 61/78 | 248/255 → 58/80 | 389/399 → 62/70 | 599/614 → 64/76 |

Setiap sel adalah median/p95 dalam milidetik, sebelum → sesudah. Median panggilan admin/profil yang diperiksa/proses Gum sama untuk keempat ukuran kecuali pemindaian lengkap dengan `N` profil.

| Jalur | Admin/profil diperiksa/Gum |
|---|---:|
| Startup | 2/N/2 → 2/N/2 |
| Refresh | 2/N/1 → 2/N/1 |
| Buka profil atau Private keys, pertama dan ulang | 1/0/1 → 1/0/1 |
| Back dan Esc dari profil, daftar Diagnostics pertama dan ulang | 0/0/1 → 0/0/1 |
| Simpan label | 4/N/1 → 2/0/1 |
| Connect sampai hasil | 1/1/1 → 2/1/1 |
| Back dari hasil Connect | 3/N/1 → 0/0/1 |

Semua sasaran navigasi tercapai pada baseline dan kandidat. Keluhan navigasi VPS belum muncul di simulasi. Connect menunggu pembacaan metadata sebelum menampilkan hasil, sehingga layar hasil bertambah 29–35 ms. Durasi simulasi operasi tetap sekitar 285 ms dan Back menghapus 70/105/245/455 ms pemindaian untuk 6/10/25/50 profil. Startup bertambah 33–46 ms pada median sampel ini dengan jumlah proses dan pemeriksaan tetap. Refresh berubah antara −3 dan +6 ms. Pertama dan ulang menjalankan pembacaan metadata segar, tanpa cache key atau konfigurasi. Hasil kesehatan adalah snapshot dengan waktu pemeriksaan masing-masing.

Reproduksi dari root checkout kandidat 8C.1 (`b775d72`) dengan Gum 0.17.0 di `PATH` dan Rich di Python yang dipakai.

```bash
git worktree add --detach ../vpnku-8c1-baseline 504d0c2
PYTHONPATH=../vpnku-8c1-baseline/src:tests:tests/unit python3 -B tests/benchmark_menu.py
PYTHONPATH=src:tests:tests/unit python3 -B tests/benchmark_menu.py
```

Uji menu memverifikasi bahwa perubahan gagal atau ambigu tidak diulang, cakupan pembacaan aman, kondisi dari sesi lain terlihat, hitungan online dan proxy mengikuti hasil terbaru, serta IP duplikat tetap dibandingkan terhadap snapshot profil lain. Uji PTY memeriksa Back dan Esc dengan kursor kembali ke profil yang sama. Pengukuran VPS yang masih diperlukan adalah waktu Enter di beranda sampai kursor menu profil biasa tampil, pada pembukaan pertama dan ulang dengan sekitar 10 profil aktif.

Regresi review PR #21 mengubah endpoint dan kunci dari sesi lain dengan port tetap. Saat profil dibuka ulang, hanya profil itu diperiksa dan detail memakai IP dari hasil yang baru. Pembukaan ulang tanpa perubahan cukup membaca metadata. Hasil tanpa penanda konfigurasi yang cocok ditampilkan sebagai **Unverified**. Penanda dibuat di admin dan dipakai di menu. Kontrak CLI dan JSON publik tetap sama.

## Aksi profil Tahap 8C.2

- 55 tes menu terarah lulus, termasuk tujuh tes Gum 0.17.0 di PTY. Uji Disconnect membuktikan vpn01 langsung tampil Offline dengan fokus View details. Enter berulang hanya membuka detail dan tidak memanggil Connect. PTY juga membuktikan Cancel pada Recover.
- Tes dengan backend tiruan memeriksa jumlah panggilan. Label dan autostart membaca metadata, koneksi serta proxy memakai hasil pengukuran profil terkait, dan Apply lokasi/key memeriksa ulang satu profil. Tes juga mencakup gagal sebagian, Unverified, serta penolakan saat Disconnect atau Recover dipilih dari status pemulihan yang sudah berubah.
- 15 tes terarah penggantian profil dan tunggu lock lulus. Suite akhir lulus 277 tes tanpa skip. Ruff 0.17.8 dan `git diff --check` lulus. [CI branch 8C.2](https://github.com/milyarderpro/vpnku/actions?query=branch%3Acodex%2Fprofile-actions)
- Bukti benchmark 8C.1 tetap dipakai. Uji boot dan pengujian di VPS atau 1Browser tidak dijalankan pada tahap ini.

## Impor dan pengelolaan key Tahap 8C.3

- 68 tes menu terarah lulus. Sepuluh tes Gum 0.17.0 memakai PTY dan backend simulasi. Regresi baru memeriksa satu Review & Save, fokus ke file dan folder sebelumnya, pilihan daftar panjang, serta Cancel setelah memasukkan key baru tanpa menampilkan atau menyimpannya.
- Tes unit memeriksa edit nama/label/port, key dari file atau koleksi, konfirmasi key duplikat, dan Add/Rename dari konteks key dan impor. Nama atau port yang bentrok membuat Save tidak tersedia sampai diperbaiki. Save & Connect diuji saat sehat, saat key masih dipakai profil lain, dan saat koneksi belum terverifikasi. Profil tersimpan sekali pada ketiga kondisi.
- 15 tes backend key lulus, termasuk pratinjau tanpa tulis, satu profil aktif per key, tolak hapus key yang masih dirujuk, rollback simpan, dan kontrak CLI/JSON. Suite akhir lulus 290 tes tanpa skip. Ruff 0.17.8 dan `git diff --check` lulus. [Draft PR #24 dan bukti CI](https://github.com/milyarderpro/vpnku/pull/24)
- Bukti 8C.1–2 dipakai kembali. Uji boot, pengukuran di VPS dan 1Browser ditunda.

**Review R1.** Dengan 15 file simulasi di Gum 0.17.0, satu Panah Bawah dan Enter sekarang memilih file 9 dari fokus awal file 8. File tetangga langsung terlihat. Regresi kedua memeriksa Search kosong, kembali ke fokus semula, dan pencarian file 14. Suite akhir R1 lulus 291 tes, termasuk 11 tes Gum, beserta Ruff dan pemeriksaan diff. Bukti jaringan SHA `9b468c7` tetap dipakai karena perbaikan hanya pada widget daftar. [Integrasi Ubuntu 8C.3](https://github.com/milyarderpro/vpnku/actions/runs/51745187610)

## Tahap 7B · Import, Private keys, Exclude dan Diagnostics

- Tes menu dan admin memakai konfigurasi WireGuard simulasi, penyimpanan sementara dan hasil status tiruan. Tes mencakup key otomatis dan key tersimpan, batal sebelum Save, Save & Connect ketika koneksi gagal, benturan port dan identitas key, perlindungan referensi key, aplikasi yang belum didukung dan tujuan Direct yang bertumpang tindih.
- Regresi Exclude mencocokkan tenggat menu dengan jurnal pemulihan. Tes Save, Restore dan Esc memastikan menu memakai ID transaksi yang diterima dan membiarkan timer aktif saat keluar. CLI JSON v1 memakai bentuk hasil yang sama seperti sebelumnya.
- Gum v0.17.0 diuji di pseudo-terminal 90 kolom. Isian key tersembunyi, Esc, pemulihan echo terminal, pilihan key bernama Back, serta Save dan Restore Direct diuji dengan data simulasi. Contoh layar aktual tersedia di [panduan Gum](GUM.md#import-profile).
- Workflow VPN integration menjalankan suite unit, pemeriksaan installer, dan verifikasi kernel serta pemulihan di lingkungan terisolasi. [Pemeriksaan PR #15](https://github.com/milyarderpro/vpnku/pull/15/checks)
- Regresi layar kosong di Gum 0.17.0 dengan data tiruan. Sebelum perbaikan, alamat SOCKS5 tidak terlihat di pseudo-terminal. Setelah perbaikan, Proxy list menampilkan alamat dan Back kembali ke Diagnostics. Tes halaman panjang memeriksa baris terbungkus, maju, mundur dan batal. Kecepatan baca log VPS belum diukur.

## Tahap 9A · Auto Reconnect dan stabilitas

- Baseline `2502049` lulus tes lama yang mengharapkan status `exhausted` setelah empat kegagalan simulasi. Setelah 1.000 detik tambahan timer masih memeriksa kesehatan tanpa mencoba menyambung lagi. Simulasi systemd terpisah membuktikan bahwa hasil stop dengan unit `Failed` tanpa proses tersisa ditolak, begitu juga stop yang melewati batas waktu. Pemicu awal di VPS belum diketahui.
- Tes waktu simulasi membuktikan enam kegagalan diikuti pemulihan pada percobaan ketujuh, penjadwalan ulang status lama, penyebaran profil, reset hitungan, Disconnect saat tenggat, dan operasi sibuk yang tidak menghabiskan percobaan. Tes unit juga memeriksa konflik key, stop timeout dan cgroup berisi proses, proxy yang sengaja dimatikan, jalur terlindungi, perubahan urutan DNS, fallback cache sesuai hostname dan port, endpoint IP tetap, serta IP publik yang sama. Untuk pemeriksaan IP yang gagal, timer tetap memantau tunnel yang sehat dan status memberikan alasan verifikasi.
- Suite akhir Cloud lulus 310 tes, termasuk 11 tes Gum 0.17.0 di PTY. Ruff 0.17.8 dan `git diff --check` lulus. Pada kandidat `6af0226`, CI menjalankan 299 tes unit dengan 11 tes Gum dilewati. Lab memakai WireGuard, nftables, DNS dan SOCKS5 di namespace terisolasi. Lab membuktikan proxy pulih dengan namespace tunnel yang sama, alamat kedua bekerja setelah alamat pertama diblokir, sesi profil tetangga bertahan dan guard utama tetap aktif saat putus dan pulih. Batas systemd untuk injeksi kegagalan proses diuji lewat unit dengan hasil cgroup simulasi. [Integrasi](https://github.com/milyarderpro/vpnku/actions/runs/51901689105) · [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51901689109)
- Tidak ada uji reboot tersendiri karena unit timer dan unit perlindungan boot tidak berubah. Jalur aktivasi awal diuji dengan intent autostart dan penanda resolver lama di lab. Lingkungan produksi tidak digunakan untuk pengujian.

## Tahap 9B · Kendali VPN utama

- Baseline `a3b7557` mereproduksi dua regresi. Disconnect masih memakai guard terblokir. Percobaan yang mulai pada detik 100 dan gagal pada detik 145 menjadwalkan retry pada detik 400. Kandidat menjadwalkannya pada detik 445.
- Tes unit memeriksa migrasi keadaan lama, intent Disconnect dan Connect, pilihan Kill Switch dan autostart, pembukaan jaringan bawaan ketika link hilang saat menunggu retry, serta pemulihan independen setelah pergantian terputus. Catatan pemulihan memakai referensi key tersimpan. Tes menu memeriksa peringatan IP asli sebelum mematikan Kill Switch dan pilihan yang tersedia saat VPN utama offline.
- VM Ubuntu pada `43b7c01` membuktikan jaringan bawaan setelah Disconnect dan reboot tanpa autostart, blokir host dan Docker saat Kill Switch On, IP asli saat Off, serta sambung ulang otomatis setelah endpoint kembali. Lab memakai Tailscale dan Headscale terisolasi serta login XRDP XFCE baru selama transisi. [CI VM](https://github.com/milyarderpro/vpnku/actions/runs/51913981797)
- Pada `43b7c01`, lab kernel membuktikan jalur host dan Docker, DNS, IPv6, Exclude, Public Access dan dua SOCKS5. Lab memeriksa penggantian lokasi dan key saat offline dan online, endpoint hostname, penolakan key aktif, rollback key yang gagal, dan kelanjutan sesi profil tetangga. Regresi rollback sinkron mencakup perbedaan representasi daftar izin Public Access antara snapshot dalam memori dan jurnal JSON. [Integrasi kernel](https://github.com/milyarderpro/vpnku/actions/runs/51913981752)
- Cloud lulus 320 tes termasuk 11 tes Gum di PTY. CI menjalankan 309 tes unit tanpa Gum. Ruff lint, Ruff format dan `git diff --check` lulus. [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51913981756)
- Pengujian jaringan berlangsung di lab CI. Verifikasi pemasangan dan upgrade paket final tetap tercatat di penutupan Tahap 9. Commit pencatatan hasil hanya mengubah dokumentasi sehingga memakai bukti kandidat kode `43b7c01`.

## Tahap 9C · Scheduled Reconnect

- Jam simulasi mencakup Off, pilihan baku, input khusus dan tidak valid, perubahan interval sebelum dan sesudah tenggat, dua profil jatuh tempo bersamaan, dan profil lain yang tetap sehat. Percobaan yang gagal masuk retry 9A dan menampilkan IP setelah pulih. IP yang sama juga diterima, tanpa mengulang jadwal yang lewat.
- Tes Gum menggunakan terminal semu dengan biner Gum. Tes memilih interval khusus dalam menit, membaca peringatan gangguan sesi dan memastikan satu operasi simpan.
- Lab kernel lulus pada `192c529`. Lab menguji jalur selama restart VPN utama dengan Kill Switch Off, IP terverifikasi dan sesi SOCKS5 tetangga. Restart profil tambahan mempertahankan proxy yang sengaja dihentikan. [Integrasi kernel](https://github.com/milyarderpro/vpnku/actions/runs/51954249041)
- VM Ubuntu 24.04 lulus pada `192c529`. Interval bertahan setelah Disconnect dan reboot dengan Autostart Off, lalu jadwal dimulai setelah Connect. [Ubuntu boot and recovery](https://github.com/milyarderpro/vpnku/actions/runs/51954249033)
- Lokal lulus 331 tes termasuk 12 Gum/PTY. CI lulus 319 tes unit dengan 12 tes Gum/PTY dilewati. Ruff lint, Ruff format dan `git diff --check` lulus. Commit pencatatan hasil hanya mengubah dokumentasi. [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51954249087)

## Kandidat rilis v1.2.0

- Paket dari `2e5832a9a598037472561373d04001a1aef3486b` memuat 67 berkas sesuai manifest dan lulus pemeriksaan CRC serta pemindaian rahasia. SHA-256 `aa6206793e388679cbda83c59bc0acd98167aeb29d3483da083488510d3494df` cocok di kedua job dan pada salinan workspace. [Artefak ZIP dan checksum](https://github.com/milyarderpro/vpnku/actions/runs/51956719277/artifacts/17915855538)
- Pemasangan baru dan `vpn update` dari paket resmi v1.1.1 lulus pada runner Ubuntu 24.04 terpisah dengan namespace jaringan dan mount privat serta systemd sungguhan. Kedua job menguji CLI/JSON, versi menu Gum, unit systemd, manifest instalasi dan Scheduled Reconnect Off. Upgrade mempertahankan profil, key, port SOCKS5, VPN utama, Autostart, Exclude dan Restricted Public Access. Snapshot jaringan dan unit aktif tetap sama selama pemasangan. [Instalasi baru](https://github.com/milyarderpro/vpnku/actions/runs/51956719277/job/160640665316) · [Upgrade](https://github.com/milyarderpro/vpnku/actions/runs/51956719277/job/160640665298)
- Lokal lulus 331 tes termasuk 12 Gum/PTY, validasi sintaks Bash dan JavaScript, serta metadata wheel v1.2.0. Ruff dan pemeriksaan diff lulus. Runtime antara kandidat jaringan Tahap 9 dan kandidat paket hanya berubah pada konstanta versi, sehingga bukti [kernel dan VM Tahap 9](#tahap-9c--scheduled-reconnect) dipakai kembali. Dua workflow yang otomatis terpicu dihentikan sebelum skenario kernel atau boot berjalan. [Ruff kandidat](https://github.com/milyarderpro/vpnku/actions/runs/51956719253)

## Issue #46 · Lock monitor dan pembacaan status

Lab lokal memakai berkas sementara, flock asli, jam retry terkontrol, empat worker
dan profil tambahan sintetis. Jalankan `PYTHONPATH=src:tests/unit python tests/benchmark_monitor.py`
dengan wg dan Rich. Untuk baseline, ekstrak `git archive 48e2f7b src` ke direktori
terpisah dan ganti entri src di PYTHONPATH dengan src hasil ekstraksi. Gunakan skrip
dan fixture tes yang sama pada kedua versi.

Pada setiap awal audit atau verifikasi tunggal, skrip memanggil jalur admin status.
Bila berhasil, skrip juga membuka info profil lain lewat jalur menu. Pengukuran
audit dan verifikasi tunggal masing-masing diberi jeda 20 ms per profil, pengukuran
status 5 ms per profil. Restart dan systemd disimulasikan. Kolom probe menghitung
pemanggilan pengukuran profil oleh monitor ditambah verifikasi tunggal, tanpa probe
pembaca. Jumlahnya sama sebelum dan sesudah. Satu pengukuran per skenario dan ukuran.

| Profil | Skenario | Lock tulis terpanjang (ms) | Busy | Probe | Restart | Status (ms) | Tunggu lock (ms) | Info (ms) |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 10 | Audit | 90.6 → 35.3 | 1/1 → 0/1 | 10 + 0 | 0 | 18.593 → 20.010 | 0.020 | 0.985 |
| 10 | Konflik | 293.9 → 45.1 | 4/4 → 0/4 | 40 + 0 | 3 | 17.987 → 21.624 | 0.026 | 1.123 |
| 10 | Jadwal | 127.9 → 27.2 | 3/3 → 0/3 | 10 + 2 | 1 | 19.386 → 23.705 | 0.172 | 0.750 |
| 10 | Pemulihan | 99.6 → 18.7 | 2/2 → 0/2 | 10 + 1 | 1 | 18.286 → 21.891 | 0.028 | 1.099 |
| 25 | Audit | 205.6 → 40.7 | 1/1 → 0/1 | 25 + 0 | 0 | 42.485 → 41.174 | 0.029 | 1.078 |
| 25 | Konflik | 690.5 → 53.4 | 4/4 → 0/4 | 100 + 0 | 3 | 44.652 → 42.249 | 0.031 | 0.761 |
| 25 | Jadwal | 238.7 → 86.7 | 3/3 → 0/3 | 25 + 2 | 1 | 42.877 → 44.859 | 0.034 | 0.696 |
| 25 | Pemulihan | 231.2 → 49.6 | 2/2 → 0/2 | 25 + 1 | 1 | 42.488 → 43.207 | 0.025 | 1.024 |
| 50 | Audit | 341.1 → 82.6 | 1/1 → 0/1 | 50 + 0 | 0 | 76.903 → 78.859 | 0.035 | 1.432 |
| 50 | Konflik | 1208.2 → 103.5 | 4/4 → 0/4 | 200 + 0 | 3 | 83.793 → 79.522 | 0.032 | 0.832 |
| 50 | Jadwal | 389.0 → 87.7 | 3/3 → 0/3 | 50 + 2 | 1 | 78.439 → 78.116 | 0.027 | 1.129 |
| 50 | Pemulihan | 376.5 → 68.0 | 2/2 → 0/2 | 50 + 1 | 1 | 78.504 → 77.852 | 0.024 | 0.799 |

Status menunjukkan median durasi lengkap. Pada baseline semua permintaan di
tengah probe langsung ditolak. Angka status awal berasal dari satu pembacaan
setelah monitor selesai, di luar rasio busy. Angka akhir diukur selama probe.
Dua kolom terakhir merupakan median sesudah perbaikan. Tunggu lock mencakup
pembukaan berkas sampai shared lock didapat, terpisah dari pengukuran jaringan.

Pada baseline, tick menahan changes.lock dan recovery.lock dari pengecekan
ulang sampai akhir. Konflik berulang memicu satu audit awal dan tiga audit
setelah restart. Jadwal memverifikasi IP sebelum dan sesudah restart, pemulihan
memverifikasi sekali setelah tersambung. Keduanya diikuti audit. Setelah
perbaikan, kedua lock dilepas saat pengukuran tersebut. Lock monitor khusus
mencegah dua timer melakukan retry bersamaan. Transaksi manual, perubahan
jaringan, pemeriksaan prioritas saat publikasi Off dan restart utama yang
dilindungi rollback tetap eksklusif. Perubahan berkas saat probe dapat menunda
keputusan sampai tick berikut. Angka ini tidak mengukur latensi tunnel,
durasi systemd, waktu render Gum atau penyebab insiden VPS.

Tes unit menyisipkan pembacaan dan perubahan tepat di dalam probe tanpa ambang
waktu performa. Lab kernel menggunakan dua Event untuk menahan relay selama
status JSON dan trafik tetangga diperiksa.

### R1 · Pembaca yang masih aktif di akhir audit

Dua profil On dengan urutan 10 dan 20 awalnya unik dan kedua izin aktif.
Saat IP menjadi sama, ambil shared flock melalui deskriptor lain tepat sebelum
`measure_all` kembali. Pada `ee6f283`, menahan pembaca 3,5 detik menghasilkan
BusyError, nol hold, nol restart dan kedua izin tetap aktif. Pada R1, tick
yang sama menunggu tanpa memegang recovery.lock. Setelah pembaca selesai,
monitor memvalidasi ulang keadaan, menutup hanya profil kedua lalu mencoba
restart tiga kali. Pemenang tetap aktif. Jaringan dan proxy disimulasikan.

`test_slow_reader_across_conflict_does_not_cancel_hold` memakai Event dan
flock nyata dengan jam polling simulasi. Selama monitor mengantre untuk
konflik, pembaca baru mengikuti aturan busy atau tunggu yang sudah ada.
`test_rollback_during_reader_drain_invalidates_conflict` menjalankan rollback
penanda saat menunggu dan membuktikan hasil lama dibuang tanpa hold atau restart.

Tiga pengulangan benchmark di atas menghasilkan busy **0/90** untuk permintaan
yang masuk saat probe. Angka berikut adalah median tiga hasil simulasi konflik.
Waktu menunggu pembaca 3,5 detik pada uji terpisah tidak masuk durasi lock tulis.

| Profil | Lock tulis terpanjang (ms) | Tunggu pembaca untuk masuk (ms) | Status (ms) | Info (ms) | Probe monitor | Restart |
|---:|---:|---:|---:|---:|---:|---:|
| 10 | 28,1 | 0,074 | 20,758 | 0,921 | 40 | 3 |
| 25 | 79,3 | 0,061 | 43,861 | 1,110 | 100 | 3 |
| 50 | 99,2 | 0,074 | 80,626 | 1,106 | 200 | 3 |

Durasi bervariasi antarpercobaan. Pada pemulihan biasa 25 profil, lock
terpanjang tercatat 308,1 lalu 37,8 dan 47,1 ms. Tidak ada konflik di jalur
itu. Hasil ini tidak menjamin batas latensi pada VPS.
