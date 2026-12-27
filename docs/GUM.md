# VPN Manager · Desain final menu Gum

**F13–F14 · Tahap 7.** Menu tersedia di `main` sejak `b4e55b1`. Settings masuk penyempurnaan opsional. [Status implementasi](IMPLEMENTATION_PLAN.md#tahap-7--menu-gum) · [Cara memasang dan menjalankan](QUICK_START.md#menu-interaktif)

Pemilik menjalankan `vpn menu` dari SSH atau terminal XFCE. Dari beranda, pilih profil untuk mengoperasikannya atau pilih tugas lain. CLI dan JSON tetap bisa digunakan tanpa Gum.

[Beranda](#beranda) · [Profil](#profil-vpn) · [Import](#import-profile) · [Lokasi](#change-location) · [Kunci](#private-keys) · [Proxy](#proxy-settings) · [Edit](#edit-profile) · [Exclude](#exclude) · [VPN utama](#main-vpn) · [Diagnostik](#diagnostics) · [Pengaturan](#settings) · [Implementasi](#implementasi)

## Navigasi ringkas

**Disetujui untuk v1.3.1, belum diterapkan.**

Targetnya pengguna bisa melihat nilai saat ini dan mengubahnya di tempat yang sama. Pertahankan Gum, perintah CLI dan navigasi panah, Enter, Esc. Tidak perlu menghafal tombol baru. Bagian setelah usulan ini tetap menggambarkan alur sebelumnya.

```text
vpn08 · SG · Online                    DNS OK
IP  203.0.113.8       SOCKS5  127.0.0.1:1088

› Status          Online
  Disconnect
  Restart
  Location        SG
  Private key     work
  Schedule        6h
  Auto Resolve    On
  Autostart       Off
  Proxy           On · 1088
  Edit label
  Logs
```

- Beranda tetap berisi semua profil. Enter membuka profil. Status membuka rincian teknis jika diperlukan. Tampilkan aksi sesuai kondisi profil. Setelah tindakan koneksi, fokus kembali ke Status agar Enter berulang tidak membalik tindakan. Pengaturan lain mempertahankan fokus. Esc kembali satu tingkat dengan posisi dan isian tetap ada.
- Tampilkan hasil singkat atau alasan gagal pada layar asal, tanpa halaman sukses yang hanya berisi Back. Jangan mengulang pemeriksaan jaringan penuh saat berpindah pilihan. Pertahankan fokus dan pencarian di daftar panjang. Di terminal pendek pastikan aksi koneksi langsung terlihat dan daftar dapat digulir.
- Profil tambahan dan utama menampilkan Schedule langsung. Pilih Off, interval umum atau Custom. Untuk Custom, masukkan satu nilai seperti 30m atau 6h. Tampilkan dampak pada layar pilihan. Pilihan interval biasa langsung tersimpan. Pertahankan konfirmasi untuk dampak pada akses utama.
- Auto Resolve dan Autostart menampilkan nilai langsung. Enter menampilkan tindakan kebalikannya saja jika perlu konfirmasi dampak, atau langsung mengubah nilai sederhana. Opsi Autostart yang lebih dari dua tetap bisa dipilih. Proxy menampilkan status dan port, dengan aksi mulai, berhenti atau edit sesuai kondisi.
- Lokasi dan key membuka pemilih langsung. Pertahankan konfirmasi perubahan online. Impor tetap memakai satu Review & Save. Pilih key hanya jika dibutuhkan. Edit satu kolom tanpa mengulang isian. Setelah Save kembali ke beranda dengan profil baru dipilih. Jika Save & Connect gagal, jelaskan bahwa profil sudah tersimpan.
- Private keys dan Exclude menampilkan status di daftar. Pilih item untuk melihat aksi yang berlaku tanpa halaman perantara. Setelah perubahan kembali ke item terkait atau tetangga terdekat jika terhapus. Pertahankan input kunci tersembunyi, konfirmasi hapus dan penjelasan dampak Direct.
- Diagnostics menampilkan ringkasan yang sudah tersedia beserta tindakan pemeriksaan. Lihat hasil singkat di tempat, gunakan halaman tersendiri hanya untuk isi panjang seperti log. Akses log profil langsung dari profil tanpa memilih nama lagi.
- VPN utama menampilkan Kill Switch dan Public Access beserta nilai saat ini. Pertahankan pratinjau, konfirmasi penting, Save/Restore dan timer pemulihan transaksi. Jangan meminta pengguna mengetik ID.
- Ukur jumlah Enter setelah baris sasaran disorot. Untuk profil tambahan, target perubahan jadwal umum dua Enter, Auto Resolve maksimal dua Enter termasuk konfirmasi, dan Connect satu Enter. Uji Esc, Enter berulang, fokus dan tampilan sempit lewat Gum di PTY.

## Beranda

Contoh tampilan VPN Manager v1.3.0 di Gum v0.17.0 dengan data VPN simulasi.

```text
VPN MANAGER v1.3.0   ·   Full check 17:41
Main VPN  Online        Protection  Active
Main IP   203.0.113.21  DNS         OK
Profiles  2/3 online    SOCKS5      1 active
Public Access  Automatic

↑↓ Move   Enter Select   Esc Exit
  PROFILE      LOCATION          STATUS       PUBLIC IP        PORT
› vpnmain      US NYC            Online       203.0.113.21     MAIN
  vpn01        US LTM            Online       192.0.2.15       1081
  vpn02        Singapore         Offline      —                —
  Refresh
  Exit
```

- VPN utama berada di baris teratas. Beranda membaca versi, waktu selesai pemeriksaan, mode Public Access, DNS, IP tunnel utama, jumlah profil terverifikasi online dan jumlah layanan proxy aktif. Label lokasi mengikuti konfigurasi pengguna.
- Beranda menampilkan IP tunnel. Pengukuran IP publik host tersedia lewat `vpn status --host-ip`. Jika data belum tersedia, menu menampilkan `Unknown`, `Unverified`, atau `—` sesuai kondisi.
- Di bawah 70 kolom, tabel mengecil menjadi nama, status dan port. Daftar panjang menawarkan **Search profiles**. Jika belum ada profil, beranda menampilkan **No profiles**. Pilihan Import profile, Private keys, Exclude dan Diagnostics tetap tersedia.
- **Full check** menunjukkan waktu pemeriksaan semua profil saat membuka menu, memilih **Refresh**, atau setelah perubahan global. **Check VPN health** menjalankan pemeriksaan lengkap di Diagnostics. Posisi beranda mengikuti ID profil yang dipilih.
- Edit label dan autostart profil biasa membaca ulang metadata dari backend. Aksi koneksi dan proxy memperbarui hasil profil terkait. Detail menunjukkan waktu pemeriksaan per profil. Perbandingan IP pada detail memakai hasil terakhir setiap profil. Gunakan **Check duplicate IPs** untuk memeriksa semuanya dalam satu permintaan.
- Membuka profil membaca metadata terkini dan memakai hasil kesehatan yang sudah tersedia selama sesuai. Jika pemeriksaan ulang gagal, profil ditandai **Unverified**. Pilih **Refresh** untuk memeriksa semua profil dan penetapan VPN utama lagi.

### Navigasi dan tampilan

| Tombol | Fungsi |
|---|---|
| ↑ dan ↓ | Pindah pilihan |
| Enter | Pilih atau lanjutkan |
| Esc | Kembali satu layar, keluar bila di beranda |
| Ctrl+C | Batalkan interaksi menu |
| Ketik teks | Cari di daftar yang mendukung pencarian |

Gunakan tema terminal, teks Inggris pendek dan maksimal tiga tingkat menu untuk kegiatan harian. Langkah formulir menggantikan layar sebelumnya. Gunakan sian dan `›` untuk pilihan, hijau untuk hasil sehat, abu-abu untuk nonaktif, kuning untuk peringatan atau duplikat, merah untuk kegagalan. Semua status tetap terbaca dengan `--no-color`.

Tampilkan konfirmasi untuk tindakan berisiko dengan Cancel sebagai pilihan awal. Kembali ke profil yang sama setelah tindakan. Menutup menu tidak mematikan layanan, membatalkan perubahan yang sudah diterapkan, atau menghentikan timer pemulihan.

## Profil VPN

```text
vpn01 · US LTM  ·  Online
Endpoint     wg.example.org:51820
SOCKS5       socks5://127.0.0.1:1081
Proxy state  Active
Private key  demo-key
Public IP    192.0.2.15
DNS          OK
Autostart    Enabled
Reconnect    Monitoring
↑↓ Move   Enter Select   Esc Back
› View details
  Disconnect · closes sessions
  Restart · interrupts sessions
  Change location
  Change private key
  Edit label
  Stop proxy · closes proxy sessions
  Disable autostart
  View logs
  Back
```

| Tindakan | Perilaku |
|---|---|
| Connect | Pilih sekali saat profil offline. Halaman profil menampilkan IP, DNS dan URL proxy bila tersedia. |
| Disconnect | **Closes sessions** memberi tahu bahwa koneksi dan proxy profil akan putus. Pilih sekali untuk memutus dan menjeda reconnect untuk boot ini. Pengaturan autostart tetap tersimpan. |
| Restart | **Interrupts sessions** memberi tahu bahwa sesi profil bisa terputus. Pilih sekali saat profil aktif. Halaman menampilkan IP sebelumnya dan IP sekarang jika terukur. IP bisa tetap sama. |
| Autostart | Pilih **Enable autostart** atau **Disable autostart** langsung jika hanya ada satu tindakan yang sesuai. Jika status **Unarmed**, pengaturan tersimpan dan timer belum aktif. Buka **Autostart** untuk memilih secara eksplisit antara Enable dan Disable. Koneksi saat ini tetap berjalan. |
| Change location | Pilih file konfigurasi pengganti dan tinjau dampaknya. |
| Change private key | Pilih key tersimpan atau tambahkan key, lalu tinjau perubahan profil. |
| Edit label | Edit label dan tekan Enter untuk menyimpan. ID profil tetap sama. |
| Start / Stop proxy | Pilih sekali langsung di halaman profil. **Stop proxy · closes proxy sessions** memperingatkan bahwa sesi proxy dapat terputus. Lihat alamat dan status di baris SOCKS5 dan Proxy state. |
| Proxy settings | Tambahkan port SOCKS5 jika belum ada, atau lihat informasi proxy ketika Start dan Stop belum tersedia. |
| View details / View logs | Baca status dan data konfigurasi yang aman, atau riwayat kejadian tersaring. Gunakan Esc untuk kembali. |
| Delete profile | Muncul ketika profil offline dan verifikasi admin dilakukan lagi saat menghapus. |
| Recover profile | Muncul ketika penggantian konfigurasi belum pulih. Menjalankan pemulihan yang sama dengan `vpn down` setelah konfirmasi. |

Setelah aksi rutin berhasil, lihat status dan pesan singkat di halaman profil yang sama. Misalnya, **Disconnect** pada vpn01 langsung membuka kembali vpn01 dengan status **Offline** dan pesan **Disconnected**. Pesan ada sampai pilihan atau navigasi berikutnya. Fokus masuk ke **View details** supaya Enter berulang hanya membuka informasi. Kegagalan, peringatan, dan hasil penting tetap bisa dibaca sebelum kembali.

Konfirmasi penghapusan mencantumkan ID, label, port dan dampak permanen. Key tersimpan tetap tersedia.

## Import profile

**Alur cepat** · Pilih file → pilih key bila perlu → Review & Save.

### Pilih file

```text
 SELECT CONFIGURATION
 ~/VPN-Manager/configs/Surfshark/

   ../
   USA/
   Japan/
 › sg-sng.conf
   us-nyc.conf
   Browse other folders
   Enter file path
   Back
```

- Mulai dari `~/VPN-Manager/configs/` milik pengguna pada setiap impor dan pergantian lokasi. Buat folder saat pertama diperlukan dengan izin `0700` sebagai pengguna biasa. Pertahankan izin folder yang sudah ada.
- Tampilkan subfolder dan file `.conf`. Izinkan pindah ke induk, Downloads atau folder lain yang dapat dibaca. Jika folder awal kosong atau gagal dibuka, tetap tawarkan penjelajahan dan input lokasi manual.
- Esc kembali ke folder atau langkah sebelumnya dan menyorot pilihan asal. Saat kembali ke daftar panjang, panah langsung berpindah dari pilihan sebelumnya. Pilih **Search…** di awal daftar untuk memulai pencarian kosong. Tekan Esc dua kali dari pencarian untuk kembali ke daftar lengkap.
- Jangan mengubah, memindahkan atau menyalin file sumber otomatis ke koleksi. Setelah berhasil disimpan, profil memakai konfigurasi internal sehingga tetap berfungsi saat file asal dipindah atau dihapus.

### Tentukan private key

Periksa konfigurasi lengkap terlebih dahulu. Gunakan keputusan yang sama di CLI dan Gum.

| Isi `[Interface] PrivateKey` | Hasil |
|---|---|
| Valid dan sudah dikenal | Gunakan otomatis referensi yang sama. Lewati layar pemilihan. |
| Valid dan baru | Gunakan otomatis, sarankan nama unik dan simpan kunci bersama profil saat Save. |
| Tidak ada, kosong atau tepat `<insert_your_private_key_here>` | Tampilkan pemilih key. Bila belum ada, tawarkan Add private key langsung. |
| Nilai rusak atau kolom berulang | Tolak dengan alasan tanpa memperlihatkan nilainya. |

```text
 SELECT PRIVATE KEY · sg-sng.conf
   NAME       KEY ID      PROFILES    ACTIVE
 › surf01     a72f91bc    3           1
   surf02     b83d21ef    1           1
   + Add private key
   Back
```

Menu menampilkan setiap key satu kali. **Add private key** menyiapkan key baru untuk disimpan bersama profil. Jika key itu sudah ada, **Use existing key** memakai referensi yang ada. **Rename saved key** mengubah nama key yang sudah ada dan mengembalikan fokus ke key itu. File yang sudah dipilih tetap dipakai. Perubahan nama key tersimpan berlaku saat Enter ditekan. **Cancel** sebelum Save membuang isian impor dan key baru. CLI noninteraktif menolak sumber key yang hilang atau bertentangan dengan key valid di file. Public key server tetap berasal dari `[Peer]`.

### Pengaturan dan ringkasan

Contoh layar Review & Save di Gum.

```text
REVIEW & SAVE
File         sg-sng.conf
Profile      vpn03
Label        sg sng
SOCKS5       socks5://127.0.0.1:1083
Autostart    Off
Private key  demo-key · From file
Endpoint     sg-sng.example.org:51820
↑↓ Move   Enter Select   Esc Back
› Cancel
  Edit settings
  Save
  Save & Connect
```

Menu menyarankan ID profil dan port berikutnya yang belum dipakai profil lain, mulai dari `vpn01` dan `1081`. Label mengikuti nama file. Kosongkan port di **Edit settings** untuk mematikan SOCKS5. Autostart awal Off dan bisa diatur dari layar profil setelah disimpan. Ringkasan menandai key bawaan sebagai **From file**.

- **Save** menyimpan tanpa menyambungkan. Periksa kembali nama dan port saat menyimpan.
- **Save & Connect** menyimpan lalu mencoba koneksi biasa setelah pemeriksaan konflik. Jika koneksi gagal, pertahankan profil dan jelaskan bahwa penyimpanan berhasil. Jika berhasil, tampilkan IP, DNS dan URL proxy lengkap.
- **Edit settings** membuka isian nama, label, dan port. Esc kembali ke Review & Save dengan isian yang sudah diedit. Jika ada nama atau port bentrok, perbaiki isian agar Save tersedia.
- **Cancel** menutup impor. Esc dari Review & Save kembali ke pemilih key atau file dengan fokus sebelumnya. Profil tanpa port tetap profil biasa.

## Change location

Buka pemilih file dari profil tambahan. Menu mulai di `~/VPN-Manager/configs`, lalu menampilkan subfolder dan file `.conf`. Kamu bisa mengetik path file atau folder lain. Isi label lokasi baru sebelum melihat pratinjau. Jika file tanpa key, pertahankan key profil secara default. Bila file membawa key berbeda, minta pilihan eksplisit untuk mempertahankan key saat ini, menggunakan key file, atau memilih key tersimpan lain. Gunakan konfigurasi server dari lokasi baru.

```text
 CHANGE LOCATION
 Profile       vpn01
 Location      US LTM → JP TOK
 Private key   surf01 · Keep current
 SOCKS5        1081 · Unchanged
 Autostart     On · Unchanged

 › Cancel
   Apply & reconnect
```

Pertahankan ID profil, port, autostart dan pengaturan reconnect. Untuk profil online, tinjau dampak putus sesi lalu konfirmasi **Apply & reconnect**. Untuk profil offline, pilih **Apply** sekali di layar pratinjau. Profil tetap offline. Gunakan pemulihan penggantian konfigurasi milik CLI. Jika gagal, tampilkan hasil pemulihan yang sebenarnya. Bila masih tertunda, tampilkan langkah pemulihan dan hentikan tindakan lain yang konflik.

CLI menyediakan `vpn change-location PROFIL FILE --dry-run --json` untuk ringkasan. Gunakan pilihan key yang sama saat `--apply` dan teruskan `confirmation` sebagai `--confirm TOKEN` setelah pengguna memilih Apply di menu, termasuk saat offline. [Panduan CLI](QUICK_START.md#ganti-lokasi-atau-private-key)

## Private keys

CLI menyimpan satu salinan key dengan akses khusus root dan memakai public key klien sebagai referensi stabil. Buka **Private keys** dari beranda untuk mengelola koleksi. **Change private key** menggunakan pemilih yang sama. [Panduan CLI](QUICK_START.md#kelola-private-key)

Contoh aktual dari Gum v0.17.0 dengan data simulasi. Nama key **Back** muncul sebagai baris tersendiri dengan ID dan jumlah profil.

```text
PRIVATE KEYS
↑↓ Move   Enter Select   Esc Back
› Back  ·  a72f91bc  ·  1 profiles / 1 active
  demo-key  ·  b83d21ef  ·  1 profiles / 0 active
  + Add private key
  Back
```

Key ID adalah identitas pendek dari public key klien. Gunakan identitas lengkap untuk validasi. Profiles menghitung semua referensi, Active menghitung koneksi aktif yang terbukti.

| Tindakan | Alur |
|---|---|
| Add private key | Isi nama dan key tersembunyi, lalu pilih Save. Bila key sama, pilih Use existing key. Daftar kembali menyorot key tersebut. |
| Detail | Tampilkan nama, ID pendek, jumlah profil dan daftar profil terkait beserta statusnya. |
| Rename | Masukkan nama baru. Detail tetap terbuka pada key yang sama dengan nama baru. Esc kembali ke daftar dan menyorot key itu. Tunnel tetap berjalan. |
| Delete | Tolak bila ada profil terkait termasuk offline atau referensi pemulihan. Tampilkan nama profil penghalang. Untuk key bebas, tampilkan nama, ID dan Cancel sebelum Delete. |
| Change private key | Pilih key tersimpan untuk profil tambahan. Jika menambah key dari sini, **Save private key** menyimpan key ke koleksi. Layar berikutnya meminta persetujuan untuk memasangnya ke profil. |

Jangan tampilkan kembali atau edit nilai key. Untuk menggantinya, tambahkan key baru lalu ubah referensi profil. Nilai rahasia tidak boleh masuk argumen proses, log, riwayat, pesan kesalahan maupun JSON keluaran.

### Aturan pemakaian bersama

| Identitas klien | Public key server | Simpan profil | Aktif bersamaan |
|---|---|---|---|
| Sama | Sama | Ya | Tolak |
| Sama | Berbeda | Ya | Tolak |
| Berbeda | Sama atau berbeda | Ya | Diizinkan jika pemeriksaan lain lulus |

Bedakan validasi penyimpanan dari izin menyambungkan. Periksa konflik juga saat autostart, reconnect dan pergantian lokasi. Sebutkan profil yang konflik dan tawarkan memilih key lain. Jangan memutus profil lain otomatis. Satu private key hanya boleh dipakai oleh satu profil aktif, termasuk VPN utama.

## Proxy settings

```text
PROXY SETTINGS · vpn01
Status  Active
socks5://127.0.0.1:1081
↑↓ Move   Enter Select   Esc Back
› Stop proxy
  Back
```

Salin URL dari baris tersendiri. **Start proxy** tersedia saat tunnel dan perlindungan rutenya siap. **Stop proxy** meminta konfirmasi karena sesi proxy yang sedang berjalan dapat tertutup. Jika profil belum memiliki port, **Add SOCKS5 port** menyarankan nomor berikutnya yang belum dipakai profil, mulai 1081. CLI memeriksa port yang dimasukkan. Penggantian port dari menu masuk backlog.

## Edit profile

**Edit label** dan **Change private key** dibuka langsung dari layar profil. Pilih key dari koleksi atau tambahkan key. Untuk profil online, menu menunjukkan dampak dan meminta persetujuan sebelum menyambungkan ulang. Detail konfigurasi hanya menampilkan kolom aman, termasuk nama key dan endpoint.

## Exclude

Contoh aktual dari Gum v0.17.0 dengan data simulasi.

```text
EXCLUDE
Direct uses your real public IP.
↑↓ Move   Enter Select   Esc Back
› 3  Application  Example Chat  ·  Enabled
  4  IP address  192.0.2.44  ·  Enabled
  5  Subnet  198.51.100.0/24  ·  Disabled
  + Add application
  + Add IP address
  + Add subnet
  Back
```

Status **Enabled** dan **Disabled** menunjukkan aturan tersimpan. Gunakan [batas kompatibilitas aplikasi](EXCLUDE_APP.md) sesuai versi terpasang.

| Pilihan | Alur |
|---|---|
| Add application | Cari nama aplikasi terinstal, tampilkan ID bila ada nama sama dan alasan bagi entri yang tidak didukung. Pilih aplikasi → tampilkan peringatan IP asli → Add. Minta pengguna menutup proses lama dan membuka kembali dari menu XFCE. |
| Add IP address | Masukkan IPv4 → validasi alamat dan konflik → tampilkan tujuan → Continue. |
| Add subnet | Masukkan CIDR IPv4 → tampilkan rentang dan jumlah alamat → ingatkan seluruh tujuan tersebut memakai IP asli → Cancel atau Continue. |
| Pilih aturan | Tinjau ID, target, jalur dan status. Pilih Enable atau Disable, Remove atau Back. Simpan pekerjaan sebelum menonaktifkan atau menghapus aturan aplikasi aktif karena prosesnya bisa ditutup. |

Jika perubahan memerlukan transaksi pemulihan, menu langsung menampilkan **Save** dan **Restore** memakai tenggat aktual. Periksa koneksi yang terdampak sebelum Save. Pilih Restore untuk mengembalikan aturan sebelumnya. Esc atau terminal terputus membiarkan timer pemulihan berjalan. Menu meneruskan ID transaksi secara otomatis. [Panduan pemeriksaan Direct](QUICK_START.md#7-direct-di-vm-uji)

<a id="auto-resolve-duplicate-ip--rencana"></a>

## Auto Resolve Duplicate IP

Pada profil tambahan, buka **Reconnect** → **Auto Resolve Duplicate IP** → **On** atau **Off**. Bawaan **On** mulai v1.3.1. Pilih kembali Off bila profil lama boleh berbagi IP. Layar konfirmasi **Turn On** mengingatkan bahwa sesi aktif profil bisa terputus.

Halaman **Reconnect** menampilkan **Checking**, **Resolving**, **Blocked** atau **Online** dengan profil yang berbagi IP, alasan, jumlah percobaan dan waktu retry saat tersedia. Gunakan **Off** untuk mengizinkan duplikat atau **Disconnect** untuk menghentikan percobaan. **Diagnostics** membaca kondisi koneksi. [Panduan upgrade](QUICK_START.md#auto-resolve-duplicate-ip) · [Aturan F18](PRD.md#f18--auto-resolve-duplicate-ip)

## Reconnect v1.2.0

Pada halaman profil biasa atau **Main VPN**, lihat baris **Reconnect**. Saat pemulihan berjalan, halaman itu menampilkan jumlah percobaan, waktu lokal untuk **Next retry**, dan alasan terakhir. Informasi yang sama tersedia melalui `vpn autostart PROFIL status`. Log biasa dan log di menu memakai tanggal dan jam lokal.

```text
Reconnect     Waiting
Attempts      5
Next retry    2026-12-26 08:36:00
Retry reason  SOCKS5 unavailable
```

Pemulihan berjalan selama koneksi masih diminta. **Disconnect** menghentikannya dan **Stop proxy** mempertahankan SOCKS5 dalam keadaan mati. **Blocked** menunjukkan masalah yang perlu selesai sebelum percobaan pemulihan berikutnya, seperti key yang sedang dipakai profil lain.

Pilih profil biasa atau **Main VPN**, lalu buka **Reconnect** untuk melihat atau mengatur jadwal.

```text
RECONNECT · vpn01
Auto reconnect       Monitoring
Interval             Every 6 hours
Status               Scheduled
Next reconnect       2026-12-26 18:30:00
IP before            192.0.2.10
IP after             192.0.2.11

› Scheduled reconnect
  Back
```

Pilih **Off** (bawaan), **30 minutes**, **1 hour**, **3 hours**, **6 hours**, **12 hours**, **24 hours** atau **Custom interval**. Untuk Custom, pilih menit atau jam dan masukkan bilangan bulat positif. Baca peringatan putus sesi sebelum memilih **Save**. Perubahan hanya berlaku pada profil yang dipilih. Esc membatalkan perubahan.

- Saat pemulihan aktif, **Next retry** menampilkan waktu percobaan 9A bila tersedia. Jadwal dihitung kembali setelah koneksi pulih. **Disconnect** menjeda jadwal hingga profil tersambung kembali.
- Waktu ditampilkan dalam zona lokal. IP sebelum dan sesudah ditampilkan saat terverifikasi. Satu tanda pisah berarti IP belum diketahui. IP yang sama tetap berhasil.
- Interval tersimpan setelah reboot. Pengaturan Autostart tetap berlaku secara terpisah. [Aturan reconnect](PRD.md#f12--reconnect-v120)

## Main VPN

Setelah profil utama disetel, buka dari baris pertama. Pilih aksi langsung dan tampilkan hasil pada halaman yang sama. Fokus kembali ke View details agar Enter berulang aman.

| Pilihan | Hasil |
|---|---|
| Connect | Gunakan lokasi dan key terakhir. Tampilkan IP VPN dan DNS setelah terverifikasi. |
| Disconnect · use original IP | Kembali ke internet biasa. Tampilkan Offline dan Default network. Tersedia juga saat gangguan memblokir internet. |
| Restart | Sambungkan ulang ke server yang sama. Tampilkan IP hasil pemeriksaan. |
| Change location | Pilih file → tinjau lokasi dan key → Apply saat offline atau Apply & reconnect saat online. |
| Change private key | Pilih key tersimpan atau tambahkan key melalui alur yang ada. Lokasi tetap. |
| Kill Switch · On / Off | Berlaku untuk gangguan. Jelaskan bahwa Off mengizinkan IP asli ketika VPN putus. |

Public Access, Autostart, View details, View logs dan Back tetap tersedia. Saat perlindungan benar-benar memblokir trafik, tampilkan **Internet blocked by the kill switch**. Saat jaringan bawaan dipakai, tampilkan **Default network** meskipun Kill Switch disetel On untuk gangguan berikutnya. Jangan menampilkan IP lama sebagai hasil baru. Jika perlu konfirmasi pemulihan, gunakan Save dan Restore dengan tenggat aktual.

```text
MAIN VPN · vpnmain · US NYC  ·  Online
Connection     Verified
Protection     Active
Kill Switch    On
Public Access  Automatic
Public IP      203.0.113.21
DNS            OK
Autostart      Enabled
Reconnect      Monitoring
↑↓ Move   Enter Select   Esc Back
› View details
  Disconnect · use original IP
  Restart
  Change location
  Change private key
  Kill Switch
  Public Access
  Autostart
  View logs
  Back
```

Saat VPN utama turun, pilih **Connect** untuk memakai lokasi terakhir atau **Disconnect · use original IP** untuk membatalkan pemulihan dan kembali ke jaringan bawaan. Kill Switch tetap tersimpan untuk gangguan berikutnya. Ubah ke **Off** hanya setelah membaca dampak penggunaan IP asli. Penggantian lokasi dan key memakai pratinjau yang sama dengan profil tambahan. Log menampilkan kejadian tersaring dari unit boot, LAN dan reconnect.

Jika VPN utama belum disetel, **Preview Main VPN** menampilkan **Kill Switch Off** dan peringatan bahwa trafik dapat memakai IP publik asli saat VPN utama mengalami gangguan. Ini bawaan aktivasi pertama mulai v1.3.0. Upgrade mempertahankan pilihan tersimpan dan memakai **On** untuk konfigurasi lama tanpa nilai Kill Switch. Gunakan CLI untuk aktivasi awal, pelepasan konfigurasi utama dan pemulihan darurat. [Panduan CLI](QUICK_START.md#kendali-vpn-utama)

### Public Access

Pilih **Automatic** untuk balasan layanan publik IPv4 yang sudah ada, **Restricted** untuk balasan SSH dan XRDP berdasarkan izin tersimpan, atau **Disabled** untuk menonaktifkan pengecualian. Jika belum ada VPN utama, pilihan menjadi mode tersimpan untuk aktivasi berikutnya.

Menu menunjukkan pratinjau sebelum menerapkan mode sementara. Buka koneksi admin baru untuk memeriksa akses, lalu pilih **Save** untuk menyimpan atau **Restore** untuk mengembalikan mode sebelumnya. Angka di atas layar mengikuti tenggat transaksi aktual. Menu meneruskan ID transaksi secara otomatis. Esc atau putusnya sesi terminal membiarkan timer pemulihan systemd tetap berjalan.

## Diagnostics

Jika operasi berlangsung lebih dari 300 ms, menu menampilkan indikator berputar dan nama aktivitas. Setelah sekitar 1,3 detik, **Waiting for VPN Manager** berarti aplikasi masih menunggu hasil. Durasi itu tidak menunjukkan penyebab keterlambatan. Gunakan **Next page** dan **Previous page** untuk laporan panjang. Pilih **Back** atau tekan Esc untuk kembali.

Contoh aktual dari Gum v0.17.0 dengan data simulasi.

```text
DIAGNOSTICS
↑↓ Move   Enter Select   Esc Back
› Check VPN health
  Check public IP
  Check duplicate IPs
  Check dependencies
  Proxy list
  View logs
  Back
```

| Pilihan | Informasi dan tindakan |
|---|---|
| Check VPN health | VPN utama, perlindungan, DNS, profil online, proxy aktif dan keunikan IP. Hanya tampilkan All checks passed jika seluruh pemeriksaan yang relevan lulus. |
| Check public IP | Ukur IP host secara independen atas permintaan. Tampilkan IP host, IP VPN utama dan hasil Verified, Mismatch atau Failed. |
| Check duplicate IPs | Tampilkan IP tiap profil aktif dan profil yang sama IP-nya. Bedakan IP belum terverifikasi dari duplikat. Profil sengaja offline dikecualikan. |
| Check dependencies | Gunakan hasil doctor untuk Ubuntu, WireGuard, namespace, DNS, Docker dan Tailscale. Tampilkan tindakan untuk dependensi yang kurang. |
| Proxy list | Tampilkan profil, alamat SOCKS5 lengkap dan status layanan. Status layanan saja belum memastikan IP keluar. |
| View logs | Pilih profil bila dibuka dari beranda. Tampilkan waktu, tingkat, komponen dan kejadian tersaring. Sediakan Refresh, View details dan Back. |

```text
 RECENT LOGS · vpn01
 14:32:01  INFO   Tunnel   Connected
 14:32:02  INFO   Proxy    Listening

 › Refresh      View details      Back
```

## Settings

Opsional setelah alur utama stabil. Sembunyikan menu sampai pengaturan benar-benar tersedia.

| Pilihan | Nilai awal dan fungsi |
|---|---|
| Config folder | `~/VPN-Manager/configs/` untuk impor dan pergantian lokasi. Mengubah folder tidak memindahkan data. |
| Default port | 1081 sebagai awal pencarian port bebas. Tidak mengubah proxy yang sudah ada. |
| Color output | On mengikuti terminal. `--no-color` tetap dihormati. |
| Version | Versi program terpasang. |
| Check for updates | Periksa versi melalui mekanisme resmi jika tersedia. Jangan menginstal pembaruan otomatis. |

## Pesan dan penanganan gagal

Tampilkan alasan singkat dan langkah berikutnya. Gunakan log tersaring untuk detail. Jangan mencetak traceback, konfigurasi mentah atau rahasia.

| Kondisi | Contoh pesan | Tindakan |
|---|---|---|
| Sibuk, kode 4 | VPN busy. | Menu menunggu kunci awal hingga 3 detik untuk Refresh, pemeriksaan status dan IP, daftar profil dan proxy, detail, log serta Connect profil tambahan. Batas ini hanya berlaku sebelum operasi dimulai. Jika muncul **Request not started**, pilih Refresh dan periksa status sebelum mencoba lagi. Aplikasi tidak mengulang aktivasi. |
| Port terpakai | Port 1081 is used by vpn01. | Tawarkan port bebas, input lain atau Cancel. |
| Konfigurasi tidak valid | Missing server public key. | Pilih file lain atau batal. |
| Key duplikat | Key already saved as surf01. | Gunakan referensi yang ada. |
| Konflik koneksi | WireGuard peer in use by vpn01. | Pilih key lain atau kembali. |
| Koneksi gagal | DNS verification failed. | Retry atas pilihan pengguna, View logs atau Back. |
| Izin ditolak | Permission denied. | Tampilkan akun atau izin yang diperlukan tanpa mencoba menaikkan hak akses sendiri. |

Jika hasil operasi perubahan tidak diketahui, baca status dahulu. Jangan mengulang perubahan otomatis.

## Implementasi

### Navigasi ringkas

```text
vpn menu
├── Main VPN       Connection · Public Access · Autostart · Details · Logs
├── Profile        Connection · Location · Private key · Label · Proxy · Autostart · Details · Logs · Delete
├── Import profile
├── Private keys
├── Exclude
├── Diagnostics
├── Refresh
└── Exit
```

### Integrasi dengan CLI

Alur menu mengikuti [PRD F13–F14](PRD.md), [rencana awal 3C](https://github.com/milyarderpro/vpnku/blob/b799a428781fe3ba7e60d19ffd9099e238098659/docs/IMPLEMENTATION_PLAN.md#L153-L160) dan [PRD awal](https://github.com/milyarderpro/vpnku/blob/b799a428781fe3ba7e60d19ffd9099e238098659/docs/PRD.md#L57-L58).

```text
Gum TUI ───┐
           ├── Operasi bersama → validasi admin → Linux / systemd
CLI / JSON ┘
```

Menu menggunakan [Gum](https://github.com/charmbracelet/gum) 0.17+ untuk pilihan dan konfirmasi yang diawali Cancel (`choose`), pencarian (`filter`), isian (`input`) serta navigasi halaman laporan (`choose`). Rich merender ringkasan dan kolom terminal. Pratinjau, penerapan, konfirmasi dan pemulihan melewati operasi admin yang sama dengan CLI.

- Integrasikan menu di [CLI](../src/vpn_manager/cli.py) dengan modul tampilan Python. Gunakan kembali jalur layanan dan [pemeriksaan admin](../src/vpn_manager/admin.py). Jangan menggandakan logika jaringan, menjalankan Gum sebagai root atau mengubah hak pemilik dan agen.
- Gunakan data terstruktur dan ID asli, jangan mengurai tabel terminal atau menjalankan teks pilihan lewat shell. Pastikan tindakan masih sesuai dengan target ketika daftar berubah. Hormati kunci transaksi dan izin admin.
- Simple Installer dan `vpn update` mulai v1.1.1 menyiapkan Gum untuk menu. Pemeriksaan versi di `vpn menu` dan `vpn doctor` berjalan sebagai pengguna biasa. Menu membutuhkan terminal interaktif. CLI dan JSON v1 tetap mandiri dengan satu objek JSON per perintah dan kode keluar 0–4. [Cara memasang dan menjalankan](QUICK_START.md#menu-interaktif)
- Tanpa daemon, database, API web atau pemantauan terus-menerus. Jangan membuka atau mengubah konfigurasi 1Browser.

### Kesiapan fungsi

Lihat [daftar perintah CLI](../src/vpn_manager/arguments.py) dan [panduan penggunaan](QUICK_START.md).

| Fungsi | Dukungan |
|---|---|
| Beranda, detail dan autostart | Tersedia lewat `status`, `info`, `autostart` |
| Connect, Disconnect, Reconnect | Tersedia lewat `up`, `down`, `restart` |
| Edit label dan hapus profil | Tersedia lewat `label`, `delete` |
| Impor lengkap dan impor tanpa key | Tersedia lewat `import`, dengan pemakaian ulang otomatis, `--key` dan `--new-key`. Penggantian konfigurasi lengkap tetap tersedia lewat `replace`. |
| Proxy dan log | Tersedia lewat `proxy add/start/stop/list`, `logs` |
| Exclude | Tersedia lewat `exclude apps/list/add/enable/disable/remove` sesuai dukungan tiap jalur buka |
| Diagnostics | Tersedia lewat `doctor`, `status --host-ip`, `check --duplicates` |
| Private keys dan shared key | `keys add/list/info/rename/delete` tersedia. Profil dapat memakai key tersimpan secara bergantian. |
| Change location dan Change private key | Tersedia lewat `change-location` dan `change-key`, dengan pratinjau, konfirmasi online, dan pemulihan. |
| Change port dan Exclude session status | Perlu dukungan CLI sebelum ditampilkan |
| Gum dan Settings | Tahap 7A dan 7B tersedia di `main`. Settings masuk penyempurnaan opsional. |

### Urutan setelah rilis

| Tahap usulan | Hasil |
|---|---|
| 5 | Public Access tersedia di CLI. Pilihan mode tersedia di Gum mulai 7A |
| 6 | Private Key Manager, pemakaian bersama, impor fleksibel dan pergantian lokasi |
| 7A | Beranda Gum, profil, VPN utama, proxy dan autostart |
| 7B | Impor, Private keys, Exclude dan Diagnostics |
| 8 | Penyempurnaan berdasarkan kebutuhan, termasuk Settings bila diperlukan |

Gunakan satu branch dan satu PR untuk 7A dan 7B. Jadwal ini tidak mengubah cakupan rilis yang sedang disiapkan. Saat implementasi dimulai, pakai satu checklist di plan. Uji alur dengan data tiruan untuk daftar kosong, layar sempit, pilihan berubah, pembatalan, izin ditolak, status sibuk, operasi bersamaan, Gum tidak tersedia dan JSON tanpa dialog. Pastikan dua format impor mengikuti keputusan key dan konflik yang sama dengan CLI. Gunakan kembali bukti jaringan yang masih berlaku. Jangan mengulang uji boot hanya karena perubahan tampilan.
