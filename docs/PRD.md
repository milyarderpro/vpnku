# VPN Manager — Dokumen kebutuhan produk v1.0

**Status** · Rancangan untuk implementasi · 22 Desember 2026  
**Target** · Ubuntu Desktop 24.04 dan VPS Ubuntu 24.04 dengan XFCE  
**Panduan pengerjaan** · [Rencana implementasi](IMPLEMENTATION_PLAN.md)

## 1. Hasil yang ingin dicapai

Pengguna bisa membuka beberapa profil 1Browser dengan jalur internet berbeda, memakai satu VPN utama untuk sistem, dan memilih aplikasi atau tujuan yang boleh memakai IP asli. Semua dikelola dari terminal dengan perintah yang sama di PC dan VPS. Setiap mesin memiliki pengaturan sendiri.

Prioritas pertama adalah membuat dua profil browser bisa dipakai secara bersamaan di PC. Implementer menguji fungsi WireGuard, namespace, SOCKS5, DNS, pemeriksaan IP dan isolasi melalui CLI serta pengujian terisolasi. Pengguna menjalankan uji manual 1Browser. Integrasi browser siap dipakai setelah pengujian manual lulus. Perlindungan seluruh sistem baru tersedia setelah tahap VPN utama selesai. Rilis v1.0 mencakup kedua mesin, pengecualian, dan pemulihan akses jarak jauh.

### Pengguna dan hak akses

| Pengguna | Kebutuhan |
|---|---|
| Pemilik mesin | Impor konfigurasi, atur jalur, kelola izin dan pulihkan jaringan |
| Pengguna harian | Lihat status dan operasikan profil yang diizinkan lewat menu Gum atau CLI |
| Agen AI seperti Hermes dan OpenCode | Periksa kesiapan dan operasikan profil yang diizinkan tanpa dialog interaktif atau akses kunci |

## 2. Pengalaman sehari-hari

Contoh berikut menunjukkan satu mesin. Nama, kota, dan port bisa diganti. Lokasi adalah label dari pengguna. IP yang terukur menjadi acuan untuk pemeriksaan duplikat.

| Pemakai | Jalur | Contoh lokasi | Pengaturan |
|---|---|---|---|
| Aplikasi umum, Git, APT, API eksternal 9Router, Docker bridge | utama | Seattle | Otomatis setelah VPN utama diaktifkan |
| 1Browser M1 | vpn01 | New York | SOCKS5 127.0.0.1 port 1081 |
| 1Browser M2 | vpn02 | Miami | SOCKS5 127.0.0.1 port 1082 |
| Firefox yang sengaja dikecualikan | Direct | IP asli mesin | Buka lewat peluncur Direct |
| Hermes ke 9Router | Lokal | Mesin sendiri | 127.0.0.1 port 20128 |
| SSH, Tailscale dan desktop jarak jauh | Administrasi | Jalur yang disetujui | Tetap tersedia saat VPN utama mati |

1. Pemilik mengunduh berkas WireGuard dari Surfshark dan memakai pasangan kunci berbeda untuk setiap koneksi bersamaan, termasuk di mesin lain.
2. Impor dua berkas, pilih nama dan port tetap, lalu sambungkan. Tunggu sampai pemeriksaan koneksi selesai.
3. Di pengaturan bawaan masing-masing profil 1Browser, pilih SOCKS5 dan simpan alamat dari tabel. Buka profil lewat Profile Manager seperti biasa. Alamat lokal merujuk ke mesin yang menjalankan browser, termasuk saat layar VPS dilihat lewat Remmina.
4. Bandingkan IP dari dalam M1 dan M2 dengan IP proxy masing-masing. Mulai pekerjaan yang butuh IP berbeda hanya setelah keduanya terverifikasi dan berbeda.
5. Untuk mengganti lokasi, hentikan pekerjaan profil, ganti konfigurasi dan periksa ulang. Nama dan port tetap. Profil lain terus bekerja.
6. Untuk mengaktifkan VPN sistem, siapkan profil ketiga, jalankan pemeriksaan mesin, terapkan dengan timer pemulihan, lalu konfirmasi setelah koneksi diuji.

## 3. Kebutuhan wajib dan kriteria penerimaan

| ID | Kebutuhan | Lulus bila |
|---|---|---|
| F01 | Instalasi dan pemeriksaan mesin | Instalasi berulang aman, dependensi diperiksa, tidak ada perubahan jalur internet sebelum pengguna mengaktifkannya. Pemeriksaan menjelaskan masalah dan langkah perbaikan. |
| F02 | Kelola profil | Bisa impor, lihat, ubah label, ganti konfigurasi, hubungkan, putuskan, sambungkan ulang dan hapus. Tolak nama, kunci aktif, berkas atau port yang bentrok. Penggantian gagal mempertahankan konfigurasi lama. |
| F03 | VPN profil independen | Minimal dua profil dan satu VPN utama bisa aktif bersamaan. Mematikan satu koneksi tidak mengubah jalur koneksi lain. Menutup terminal tidak mematikan layanan. |
| F04 | SOCKS5 lokal tetap | Satu port per profil tambahan. Port tetap setelah ganti lokasi atau reboot. Tidak bisa diakses dari LAN, Tailscale atau internet. Proxy tidak memiliki jalan keluar cadangan. |
| F05 | Integrasi 1Browser | Pada uji manual pengguna, M1 dan M2 menunjukkan IP proxy masing-masing. Saat proxy atau VPN M1 mati, permintaan baru M1 gagal dan M2 tetap bekerja. Pengguna mencatat hasil DNS, WebRTC, IPv6 dan UDP/QUIC. |
| F06 | VPN utama | Maksimal satu profil utama. Aplikasi umum dan internet Docker bridge melewatinya. Permintaan lokal tetap lokal. Profil yang sedang dipakai proxy tidak bisa langsung dijadikan utama. |
| F07 | Blokir saat putus | Setelah perlindungan utama diaktifkan, putus manual, gangguan, restart layanan dan reboot tidak membuka internet langsung untuk trafik yang dilindungi. DNS mengikuti jalur terkait. Blokir IPv6 internet jika tidak didukung. |
| F08 | Pengecualian | Bisa tambah, lihat, nonaktifkan, aktifkan dan hapus aturan aplikasi, IP dan subnet. Pengguna melihat peringatan IP asli. Aturan Direct tidak berlaku pada profil terisolasi. |
| F09 | Akses administrasi | Sesi lama bertahan dan login baru berhasil melalui jalur yang digunakan mesin. SSH NAT, Tailscale, XRDP lewat Remmina, SFTP dan noVNC privat diuji sesuai layanan yang terpasang. Tidak ada port admin baru yang dibuka. |
| F10 | Pemulihan | Perubahan berisiko disertai salinan kondisi awal dan timer independen. Tanpa konfirmasi, pengaturan sebelumnya kembali meskipun terminal ditutup. Tersedia pemulihan darurat lewat console. |
| F11 | Status dan IP | Tampilkan kesehatan tunnel, proxy, DNS, blokir, IP keluar, waktu cek, perubahan dan duplikat per mesin. Hasil lama tidak boleh terlihat sebagai hasil baru. |
| F12 | Sambung otomatis | Gangguan memicu percobaan ulang dengan jeda. Putus manual tidak memicu sambung ulang. Autostart hanya untuk profil pilihan. Semua koneksi baru diperiksa ulang. |
| F13 | Menu dan CLI | Menu Gum dan perintah memakai logika serta izin yang sama. Semua operasi harian bisa dilakukan tanpa menu. |
| F14 | Agen AI | Perintah JSON tidak menunggu input. Agen mendapat keputusan siap atau belum beserta alasan, tanpa kunci dan tanpa hak admin bebas. |
| F15 | Pemeliharaan | Log bebas rahasia. Pemasangan ulang mempertahankan pengaturan. Pencopotan membersihkan komponen milik aplikasi saja dan menjelaskan dampaknya pada IP asli. |

## 4. Aturan jalur dan kondisi gagal

Urutan keputusan untuk koneksi baru berlaku dari atas ke bawah. Akses lokal dan administrasi hanya diberikan pada ruang jaringan serta layanan yang memang membutuhkannya.

1. Izinkan komunikasi lokal yang diperlukan, koneksi administrasi yang disetujui dan paket pembentuk VPN melalui jalur yang ditentukan. Jangan beri akses umum ke jaringan host dari profil.
2. Kunci trafik profil ke VPN profilnya. Aturan global tidak boleh mengalihkannya ke Direct.
3. Gunakan jalur aplikasi yang dipilih melalui peluncur terkelola.
4. Terapkan aturan IP atau subnet Direct pada trafik umum host.
5. Gunakan VPN utama untuk sisanya setelah diaktifkan. Sebelum aktivasi pertama, tampilkan dengan jelas bahwa sistem masih memakai jaringan bawaan.

| Kejadian | Sistem umum | M1 | M2 | Direct dan administrasi |
|---|---|---|---|---|
| Semua sehat | VPN utama | vpn01 | vpn02 | Sesuai aturan |
| VPN utama mati | Diblokir | Tetap jalan | Tetap jalan | Tetap jalan |
| vpn01 mati | VPN utama | Diblokir | Tetap jalan | Tetap jalan |
| Proxy M1 mati | VPN utama | Permintaan baru gagal | Tetap jalan | Tetap jalan |
| Jaringan fisik mati | Tidak tersedia | Tidak tersedia | Tidak tersedia | Akses jarak jauh bisa terputus |

**Batas pengecualian v1.0.** Aplikasi yang dikecualikan harus dibuka lewat peluncur terkelola atau perintah sekali jalan. Jika aplikasi mengalihkan pekerjaan ke proses lama, hentikan peluncuran atau minta pengguna menutup proses lama. Jangan mengklaim aturan sudah aktif tanpa bukti. Aturan tujuan berlaku pada IP atau subnet host, tanpa menerka domain. Docker bridge tetap dilindungi VPN utama. Pengecualian per kontainer di luar cakupan. Tolak aturan yang membuka seluruh internet seperti 0.0.0.0/0 dan ::/0.

**Batas SOCKS5.** Pengaturan proxy browser hanya melindungi koneksi yang benar-benar dikirim ke proxy. Status proxy sehat tidak membuktikan seluruh trafik browser aman. Jika pengujian menemukan jalan keluar lain, tahan rilis integrasi tersebut sampai ada perbaikan yang diuji. Jangan mengubah data profil, cookie atau sesi pengguna.

## 5. Kesiapan koneksi dan perubahan IP

Dashboard membedakan profil nonaktif, sedang menyambung, sedang diperiksa, sehat, bermasalah, diblokir dan belum diketahui. Duplikat IP ditampilkan sebagai peringatan terpisah beserta nama profil terkait. Status perlindungan sistem ditampilkan terpisah dari status profil.

- Periksa saat tersambung, setelah sambung ulang, atas permintaan dan berkala. Nilai awal yang diusulkan adalah setiap 60 detik dengan masa berlaku hasil 120 detik. Batalkan hasil lama segera setelah koneksi berubah.
- Ukur IP dari dalam VPN dan melalui proxy bila dipakai. Hasil harus cocok untuk keluarga alamat yang sama. Pemeriksaan DNS harus dilakukan melalui jalur terkait. Jika layanan pemeriksa gagal, tandai belum terverifikasi. Jangan menyimpulkan VPN mati hanya dari satu layanan eksternal.
- Bandingkan IP terverifikasi semua profil aktif di mesin yang sama, termasuk utama. Berkas atau kota berbeda tidak menjamin IP berbeda. Jika ada hasil yang belum diketahui, pemeriksaan keunikan belum lulus.
- Mode **Normal** melanjutkan koneksi setelah perubahan IP. **Notify** juga menampilkan peringatan dan menjadi pilihan awal. **Strict** menahan trafik pengguna saat verifikasi dan saat IP berbeda dari IP yang disetujui. Pemilik menyetujui IP pertama dan setiap perubahan berikutnya. Simpan IP acuan melewati reboot. Hanya pemeriksaan terkontrol yang boleh berjalan selama blokir.
- Strict tidak menjamin IP statis. Perubahan di tengah sesi bisa terjadi sebelum pemeriksaan berikutnya. Saat perubahan terdeteksi, blokir juga aliran pengguna yang sudah terbuka. Jangan menyetujui IP baru otomatis.
- Status siap membutuhkan koneksi, DNS, perlindungan jalur dan hasil IP yang masih berlaku, ditambah proxy sehat bila dikonfigurasi. Mode Strict memerlukan persetujuan yang cocok. Tambahkan syarat IP unik hanya ketika diminta. Kesiapan CLI dan hasil uji manual browser dicatat terpisah.

## 6. Antarmuka produk

Ketik `vpn` untuk membuka **Dashboard**, **Kelola VPN**, **Impor**, **Pengecualian**, **Pengaturan**, **Diagnostik dan pemulihan**, atau **Keluar**. Detail profil menampilkan lokasi, IP, alamat proxy yang bisa disalin, pemeriksaan terakhir, masalah dan tindakan perbaikan. Teks status harus tetap terbaca tanpa warna.

Kontrak perintah berikut adalah rancangan. Nama berkas, profil dan alamat hanya contoh.

| Tujuan | Perintah |
|---|---|
| Pemeriksaan | `vpn doctor` · `vpn status --json` · `vpn logs vpn01` |
| Profil | `vpn import ~/Downloads/ny.conf vpn01` · `vpn list` · `vpn info vpn01` · `vpn label vpn01 M1` |
| Perubahan | `vpn replace vpn01 ~/Downloads/sg.conf` · `vpn delete vpn01` |
| Koneksi | `vpn up vpn01` · `vpn down vpn01` · `vpn restart vpn01` |
| Proxy | `vpn proxy add vpn01 1081` · `vpn proxy start vpn01` · `vpn proxy stop vpn01` · `vpn proxy list` |
| Pemeriksaan IP | `vpn ip vpn01` · `vpn check --duplicates` · `vpn ready vpn01 --unique --json` |
| Kebijakan | `vpn policy vpn01 ip-change strict` · `vpn approve-ip vpn01 203.0.113.21` · `vpn autostart vpn01 on` |
| VPN utama | `vpn main utama --dry-run` · `vpn main utama --timeout 180` · `vpn confirm ID` |
| Aplikasi | `vpn run direct firefox` · `vpn run vpn01 firefox` · `vpn exclude add app firefox` |
| Tujuan | `vpn exclude add ip 203.0.113.10` · `vpn exclude add subnet 192.168.1.0/24` |
| Aturan | `vpn exclude list` · `vpn exclude disable ID` · `vpn exclude enable ID` · `vpn exclude remove ID` |
| Pemulihan | `vpn rollback ID` · `vpn emergency-reset` |

Contoh jawaban ketika tugas memerlukan IP berbeda.

```json
{
  "schema_version": 1,
  "profile": "vpn01",
  "state": "healthy",
  "ready": false,
  "reasons": ["duplicate_ip"],
  "proxy": "socks5://127.0.0.1:1081",
  "public_ip": "203.0.113.21",
  "duplicates": ["vpn02"],
  "dns_check": "passed",
  "route_protected": true,
  "verified_at": "2026-12-22T08:00:00+07:00"
}
```

Keluaran JSON berisi satu objek tanpa dekorasi. Gunakan kode keluar 0 untuk operasi berhasil, 1 untuk belum siap atau gagal, 2 untuk masukan salah, 3 untuk izin ditolak dan 4 untuk perubahan lain yang masih berlangsung. Perintah status boleh berhasil membaca profil yang sedang mati. Perintah kesiapan harus mengembalikan 1 jika syaratnya gagal.

## 7. Keamanan dan batas operasional

- Python 3 menangani logika bersama. Gum untuk menu, Bash untuk instalasi, JSON untuk pengaturan, systemd untuk layanan dan journal untuk log. Gunakan WireGuard, ruang jaringan Linux, iproute2 dan nftables. Uji microsocks sebelum menetapkannya.
- Pengguna biasa menjalankan menu dan aplikasi. Komponen berizin admin hanya menerima operasi yang ditentukan. Agen hanya boleh membaca status dan mengoperasikan profil tambahan yang diizinkan. Perubahan utama, Direct, persetujuan IP, penghapusan, pemulihan dan perubahan perlindungan khusus pemilik.
- Terima hanya parameter WireGuard yang didukung. Tolak perintah tambahan dari berkas impor. Kunci disimpan dalam direktori khusus root dengan izin 0700 dan berkas 0600. Jangan masukkan rahasia ke log, JSON, argumen proses atau Git.
- Satu perubahan jaringan pada satu waktu. Simpan pengaturan secara atomik. Jangan menghapus aturan firewall pihak lain atau menimpa Netplan. Batasi proxy ke loopback. Pada mesin multi-pengguna batasi juga pengguna lokal atau nyatakan mesin belum didukung.
- Bedakan putus biasa yang mempertahankan blokir dengan pemulihan ke kondisi awal yang bisa mengembalikan IP asli. Peringatkan pemilik sebelum perubahan berisiko. Jangan menguji perubahan utama di VPS tanpa jalur pemulihan yang sudah dicoba.
- Kondisi awal v1.0 mengasumsikan satu pemilik tepercaya per mesin. Jaringan Docker khusus, aplikasi yang memakai ruang jaringan sendiri dan konfigurasi yang belum diuji harus ditandai sebagai belum didukung.

## 8. Batas rilis

**Implementasi teknis Tahap 1** dapat ditutup setelah checklist teknis lulus. Dua peer WireGuard sungguhan di namespace uji dapat memakai DNS dan pemeriksa IP HTTPS lokal sebagai bukti teknis. Implementer menyiapkan panduan dan tidak membuka, menjalankan, atau mengubah 1Browser.

**Kelayakan integrasi browser** ditentukan oleh uji manual pengguna dengan dua profil Surfshark nyata, IP berbeda, bukti isolasi saat putus, port lokal tertutup dari luar dan jaringan host tetap seperti semula. Gunakan [panduan uji manual](TESTING.md#pengujian-manual-1browser-oleh-pengguna).

**Rilis v1.0** memerlukan seluruh F01–F15 lulus pada lingkungan yang sesuai, termasuk uji reboot, kegagalan jaringan, pemulihan otomatis dan login baru di VPS. Kegagalan isolasi, kebocoran kunci, IP asli keluar tanpa izin atau akses admin hilang menghalangi rilis.

**Ditunda** mencakup pengecualian domain dan wildcard, grup profil, riwayat IP, statistik bandwidth, backup terintegrasi, pembaruan otomatis, GUI, pengambilan server otomatis, rotasi IP, sinkronisasi antarmesin, OpenVPN dan aturan per kontainer. Pengaturan jendela, SDK dan pengelolaan data 1Browser tidak diperlukan.
