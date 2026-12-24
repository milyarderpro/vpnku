# VPN Manager · Desain final menu Gum

**F13–F14 · Rancangan setelah rilis.** Menu ini belum tersedia di aplikasi. Dokumen ini menjadi acuan tampilan dan perilaku. [Plan implementasi](IMPLEMENTATION_PLAN.md) tetap menjadi tempat mencatat progres. Perintah di [panduan CLI](QUICK_START.md) berlaku untuk versi yang sudah terpasang.

Pemilik menjalankan `vpn menu` dari SSH atau terminal XFCE. Dari beranda, pilih profil untuk mengoperasikannya atau pilih tugas lain. CLI dan JSON tetap bisa digunakan tanpa Gum.

[Beranda](#beranda) · [Profil](#profil-vpn) · [Import](#import-profile) · [Lokasi](#change-location) · [Kunci](#private-keys) · [Proxy](#proxy-settings) · [Edit](#edit-profile) · [Exclude](#exclude) · [VPN utama](#main-vpn) · [Diagnostik](#diagnostics) · [Pengaturan](#settings) · [Implementasi](#implementasi)

## Beranda

Semua nama, alamat, waktu, ID dan versi di contoh layar adalah ilustrasi. Layar menunjukkan rancangan lengkap. Sembunyikan tindakan yang belum didukung versi CLI terpasang.

```text
 VPN MANAGER  v1.0.0                           Checked 14:32
 ───────────────────────────────────────────────────────────
 Main VPN    Online             Protection    Active
 Main IP     203.0.113.21       DNS           OK
 Profiles    3/5 online         SOCKS5        2 active

   PROFILE    LOCATION      STATUS    PUBLIC IP        PORT
   vpnmain    US NYC        Online    203.0.113.21     MAIN
 › vpn01      US LTM        Online    192.0.2.15       1081
   vpn02      US DTW        Online    198.51.100.7     1082
   vpn03      Singapore     Offline   —                1083
   vpn04      Japan         Offline   —                1084

   + Import profile
   Private keys
   Exclude
   Diagnostics
   Settings
   Refresh
   Exit

 ↑↓ Navigate    Enter Select    Esc Exit
```

- Profil dapat dipilih langsung. Tampilkan VPN utama paling atas bila ada. Gunakan data aktual untuk versi, waktu pemeriksaan, DNS, IP tunnel utama, jumlah profil online dan layanan proxy aktif. Label lokasi berasal dari pengguna.
- IP tunnel dan IP publik host adalah dua pengukuran berbeda. Ukur IP host hanya saat diminta melalui Diagnostics. Jika data tidak tersedia, tampilkan `Unknown` atau `—`. Jangan menyimpulkan bahwa koneksi sehat hanya karena layanannya aktif.
- Saat daftar kosong, sorot Import. Saat daftar panjang, sediakan pencarian. Di bawah 70 kolom tampilkan nama, status dan port. Detail lain tetap ada di layar profil.
- Ambil satu ringkasan saat masuk, saat Refresh atau setelah tindakan. Jangan melakukan polling atau memindai aplikasi setiap kembali. Pertahankan posisi pilihan berdasarkan ID, termasuk ketika urutan berubah.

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
 vpn01 · US LTM                                      Online
 ──────────────────────────────────────────────────────────
 Public IP     192.0.2.15
 Endpoint      us-ltm.example.org
 SOCKS5        socks5://127.0.0.1:1081
 DNS           OK
 Autostart     Enabled
 Reconnect     Monitoring
 Private key   surf01

 › Reconnect
   Disconnect
   Change location
   Autostart          [ON]
   Proxy settings
   Edit profile
   View details
   View logs
   Delete profile     [Locked]
   Back
```

| Tindakan | Perilaku |
|---|---|
| Connect | Tersedia saat offline. Tampilkan hasil koneksi, DNS, IP dan proxy bila dikonfigurasi. |
| Disconnect | Saat online, putuskan hanya profil ini dan proxy terkait. Hentikan reconnect untuk boot ini. Pilihan autostart tetap tersimpan. |
| Reconnect | Saat online, gunakan restart profil. Bandingkan IP sebelum dan sesudah jika terukur. IP bisa tetap sama. |
| Autostart | Enter mengubah On atau Off untuk boot berikutnya. Perbarui tampilan setelah CLI berhasil. Mematikan autostart tidak memutus koneksi saat ini. |
| Change location | Pilih konfigurasi pengganti dengan alur di bawah. |
| Proxy settings | Kelola SOCKS5 profil ini. |
| Edit profile | Ubah label atau pilih kunci yang sudah tersimpan. |
| View details | Tampilkan data profil yang aman, alasan status dan waktu pemeriksaan. |
| View logs | Tampilkan kejadian terbaru yang sudah disaring. |
| Delete profile | Hanya untuk profil offline yang boleh dihapus. Kunci tindakan saat aktif, dilindungi sebagai VPN utama atau dalam pemulihan. |

```text
 Reconnecting vpn01…
 ✓ Connected
 Previous IP   192.0.2.15
 Current IP    192.0.2.42
 DNS           OK
 SOCKS5        Active
```

Sebelum menghapus, tampilkan ID, label, port, dampak dan peringatan permanen. Penghapusan profil tidak ikut menghapus kunci terpusat.

```text
 Delete vpn03 · Singapore · 1083?
 This action cannot be undone.
 › Cancel      Delete
```

## Import profile

**Alur cepat** · Pilih file → validasi → pilih kunci hanya bila perlu → periksa nilai otomatis → Save atau Save & Connect.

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

Tampilkan setiap key satu kali. Kembali dari Add ke alur impor tanpa mengulang pilihan file. Jika batal sebelum Save, jangan tinggalkan profil atau key baru. CLI noninteraktif menolak sumber key yang hilang atau bertentangan dengan key valid di file. Public key server tetap berasal dari `[Peer]`.

### Pengaturan dan ringkasan

```text
 PROFILE SETTINGS                 IMPORT SUMMARY
 Profile name   vpn03             File       sg-sng.conf
 Label          SG SNG            Profile    vpn03 · SG SNG
 Private key    surf01            Key        surf01
 SOCKS5         [ON]              Endpoint   sg-sng.example.org
 Port           1083              SOCKS5     127.0.0.1:1083
 Autostart      [OFF]             Autostart  Off

 › Continue                       › Save
   Edit settings                    Save & Connect
   Cancel                           Edit settings
                                    Cancel
```

Dua layar di atas muncul berurutan. Sarankan nomor profil berikutnya yang tersedia, label dari nama file, SOCKS5 aktif dan port yang tersedia berikutnya mulai 1081. SOCKS5 Off berarti tanpa port. Autostart awal Off. Untuk key bawaan file, ringkasan menyebut `From file` dan nama referensi bila tersedia.

- **Save** menyimpan tanpa menyambungkan. Periksa kembali nama dan port saat menyimpan.
- **Save & Connect** menyimpan lalu mencoba koneksi biasa setelah pemeriksaan konflik. Jika koneksi gagal, pertahankan profil dan jelaskan bahwa penyimpanan berhasil. Jika berhasil, tampilkan IP, DNS dan URL proxy lengkap.
- **Edit settings** kembali tanpa menghilangkan isian. **Cancel** membatalkan sebelum penyimpanan. Profil tanpa port tidak otomatis menjadi VPN utama.

## Change location

Buka pemilih file yang sama dari profil tambahan. Tampilkan lokasi dan IP saat ini. Jika file tanpa key, pertahankan key profil secara default. Bila file membawa key berbeda, minta pilihan eksplisit untuk mempertahankan key saat ini, menggunakan key file, atau memilih key tersimpan lain. Gunakan konfigurasi server dari lokasi baru.

```text
 CHANGE LOCATION
 Profile       vpn01
 Location      US LTM → JP TOK
 Private key   surf01 · Keep current
 SOCKS5        1081 · Unchanged
 Autostart     On · Unchanged

 › Cancel
   Apply & Reconnect
   Change private key
```

Pertahankan ID profil, port, autostart dan pengaturan reconnect. Profil online disambungkan ulang setelah persetujuan. Untuk profil offline hanya tampilkan Apply dan pertahankan kondisi offline. Gunakan pemulihan penggantian konfigurasi milik CLI. Jika gagal, tampilkan hasil pemulihan yang sebenarnya. Bila masih tertunda, tampilkan langkah pemulihan dan hentikan tindakan lain yang konflik.

CLI menyediakan `vpn change-location PROFIL FILE --dry-run --json` untuk ringkasan. Gunakan pilihan key yang sama saat `--apply` dan teruskan `confirmation` sebagai `--confirm TOKEN` setelah pengguna menyetujui perubahan online. [Panduan CLI](QUICK_START.md#ganti-lokasi-atau-private-key)

## Private keys

CLI sudah menyimpan satu salinan key dengan akses khusus root dan memakai public key klien sebagai referensi stabil. Perubahan nama mempertahankan referensi dan koneksi. Menu akan memakai perintah CLI yang sama. [Panduan CLI](QUICK_START.md#kelola-private-key)

```text
 PRIVATE KEYS
   NAME       KEY ID      PROFILES    ACTIVE
 › surf01     a72f91bc    3           1
   surf02     b83d21ef    1           1
   surf03     c14e82da    1           1
   surf04     d52f18bc    0           0

   + Add private key
   Back
```

Key ID adalah identitas pendek dari public key klien. Gunakan identitas lengkap untuk validasi. Profiles menghitung semua referensi, Active menghitung koneksi aktif yang terbukti.

| Tindakan | Alur |
|---|---|
| Add private key | Nama → input tersembunyi → validasi format, nama dan identitas → Save. Bila key sama, tawarkan Use existing key. |
| Detail | Tampilkan nama, ID pendek, jumlah profil dan daftar profil terkait beserta statusnya. |
| Rename | Validasi nama baru, lalu ubah tanpa memutus tunnel. |
| Delete | Tolak bila ada profil terkait termasuk offline atau referensi pemulihan. Tampilkan nama profil penghalang. Untuk key bebas, tampilkan nama, ID dan Cancel sebelum Delete. |
| Change private key | Pilih key tersimpan untuk profil tambahan. Pertahankan server dan gunakan ringkasan serta persetujuan dari `vpn change-key PROFIL KEY`. |

Jangan tampilkan kembali atau edit nilai key. Untuk menggantinya, tambahkan key baru lalu ubah referensi profil. Nilai rahasia tidak boleh masuk argumen proses, log, riwayat, pesan kesalahan maupun JSON keluaran.

### Aturan pemakaian bersama

| Identitas klien | Public key server | Simpan profil | Aktif bersamaan |
|---|---|---|---|
| Sama | Sama | Ya | Tolak |
| Sama | Berbeda | Ya | Hanya setelah kompatibilitas provider terbukti |
| Berbeda | Sama atau berbeda | Ya | Diizinkan jika pemeriksaan lain lulus |

Bedakan validasi penyimpanan dari izin menyambungkan. Periksa konflik juga saat autostart, reconnect dan pergantian lokasi. Sebutkan profil yang konflik dan tawarkan memilih key lain. Jangan memutus profil lain otomatis. Dukungan simultan oleh Surfshark belum terkonfirmasi.

## Proxy settings

```text
 PROXY SETTINGS · vpn01
 Status       Active
 Protocol     SOCKS5
 Host         127.0.0.1
 Port         1081

 socks5://127.0.0.1:1081

 › Stop proxy
   Change port
   Back
```

URL tampil utuh di baris tersendiri agar mudah disalin dari SSH. Jika layanan berhenti, tawarkan Start proxy. Jika belum ada port, tawarkan Enable SOCKS5 dan sarankan port tersedia. Jangan mengubah profil lain.

**Change port** menunggu CLI. Tampilkan port lama, port baru dan peringatan untuk memperbarui pengaturan aplikasi pengguna. Periksa konflik sebelum Apply. Pertahankan port lama bila perubahan gagal. Jangan mengubah konfigurasi browser.

## Edit profile

```text
 EDIT PROFILE · vpn01
 › Label          US LTM
   Private key    surf01
   View details
   Back
```

- Label → tampilkan nilai lama → input → Save. ID internal tetap, tunnel tidak perlu diputus.
- Private key → tandai Current → pilih key atau Add private key → periksa konflik. Jika online, minta persetujuan untuk menyambungkan ulang. Pulihkan konfigurasi sebelumnya bila penggantian gagal. Batasi ke profil tambahan.
- View details menampilkan ringkasan konfigurasi yang sudah disaring, tanpa isi file mentah.

## Exclude

```text
 EXCLUDE                                   Uses your real IP
   ID   TYPE     TARGET                  RULE       SESSION
 › 03   App      Google Chrome           Enabled    Active
   04   App      Example Chat            Enabled    Inactive
   05   IP       192.0.2.44              Enabled    —
   06   Subnet   198.51.100.0/24         Disabled   —

   + Add application
   + Add IP address
   + Add subnet
   Back
```

**Rule** menunjukkan aturan tersimpan. **Session** hanya untuk aplikasi. Active berarti sesi Direct terverifikasi, Inactive berarti tidak ada sesi berjalan dan Unknown berarti kondisinya belum pasti. Sembunyikan kolom hingga CLI dapat mengukurnya. Gunakan [batas kompatibilitas aplikasi](EXCLUDE_APP.md) sesuai versi terpasang.

| Pilihan | Alur |
|---|---|
| Add application | Cari nama aplikasi terinstal, tampilkan ID bila ada nama sama dan alasan bagi entri yang tidak didukung. Pilih aplikasi → tampilkan peringatan IP asli → Add. Minta pengguna menutup proses lama dan membuka kembali dari menu XFCE. |
| Add IP address | Masukkan IPv4 → validasi alamat dan konflik → tampilkan tujuan → Continue. |
| Add subnet | Masukkan CIDR IPv4 → tampilkan rentang dan jumlah alamat → ingatkan seluruh tujuan tersebut memakai IP asli → Cancel atau Continue. |
| Pilih aturan | Tampilkan ID, target, jalur, status dan sesi bila tersedia. Tawarkan Enable atau Disable, Remove dan Back. Sebelum mencabut sesi aktif, ingatkan pengguna untuk menyimpan pekerjaan karena aplikasi dapat ditutup. |

**Transaksi dengan batas waktu** · Jika CLI mengembalikan ID transaksi, segera tampilkan ID serta `vpn confirm ID` dan `vpn rollback ID` dengan ID yang tepat. Bedakan ID transaksi dari ID aturan. Tampilkan batas waktu yang dilaporkan. Jangan membuat hitung mundur baru, menunggu refresh atau mengonfirmasi otomatis. Arahkan ke [prosedur CLI](QUICK_START.md#7-direct-di-vm-uji) untuk pemeriksaan dan keputusan pemilik.

## Main VPN

```text
 MAIN VPN · US NYC                                Online
 Main IP       203.0.113.21
 Connection    Verified
 Kill switch   Active
 DNS           OK
 Autostart     Enabled
 Reconnect     Monitoring
 Private key   surf03

 › Reconnect
   Disconnect
   Autostart       [ON]
   View details
   View logs
   Back
```

Pisahkan koneksi dan perlindungan. Saat tunnel terputus dengan perlindungan aktif, tampilkan `Offline · Protection active · Internet blocked` dan tawarkan Connect. Jika perlindungan tidak terbukti, tampilkan `Protection unverified`. Jangan menjanjikan bahwa pemblokiran bekerja saat status tidak diketahui.

Peringatkan dampak reconnect dan disconnect. Contoh berikut berlaku saat perlindungan aktif.

```text
 DISCONNECT MAIN VPN
 Internet access will be blocked.
 Kill switch    Remains active
 SOCKS5         Remains independent
 Direct rules   Remain enabled

 › Cancel       Disconnect
```

Jika belum ada VPN utama, tawarkan pratinjau `vpn main NAMA --dry-run` untuk profil yang memenuhi syarat. Aktivasi pertama, penggantian profil atau key utama, pelepasan kill switch dan pemulihan darurat tetap di luar Gum awal. Rujuk ke [panduan CLI](QUICK_START.md) untuk operasi yang sudah tersedia.

**Rencana menu Gum** · Gunakan mode dari `vpn public-access show` untuk menampilkan `Public Access` di menu VPN utama. Tampilkan mode tersimpan. Pada instalasi baru, tawarkan `Automatic` tanpa isian IP atau port. Jelaskan layanan publik yang tetap dapat diakses. Sediakan `Restricted` untuk membatasi SSH dan XRDP serta `Disabled` untuk mematikan pengecualian. Jangan mengubah mode hanya karena menu dibuka.

Untuk perubahan mode, tampilkan dampak, minta persetujuan, lalu tampilkan sisa waktu dari transaksi dan pilihan `Save` atau `Restore`. Minta pengguna menguji akses sebelum menyimpan. Gum mengurus ID transaksi. Timer pemulihan tetap berjalan jika menu tertutup.

## Diagnostics

```text
 DIAGNOSTICS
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
| Sibuk, kode 4 | VPN busy. Retrying… (1/3) | Hanya pemeriksaan baca yang aman, maksimal tiga percobaan ulang. Setelah itu tawarkan Refresh. |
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
├── Main VPN       Connect / Reconnect / Disconnect · Autostart · Details · Logs
├── Profile        Connection · Location · Autostart · Proxy · Edit · Logs · Delete
├── Import         File → Key if needed → Settings → Save / Save & Connect
├── Private keys   Add · Details · Rename · Delete
├── Exclude        App · IP · Subnet · Enable / Disable · Remove
├── Diagnostics    Health · Public IP · Duplicates · Doctor · Proxies · Logs
├── Settings       Optional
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

Gunakan [Gum](https://github.com/charmbracelet/gum) untuk pilihan (`choose`), pencarian (`filter`), isian (`input`), file (`file`), konfirmasi (`confirm`), indikator proses (`spin`) dan gaya (`style`). Gunakan Rich yang sudah tersedia untuk tabel. Indikator proses tidak boleh menyembunyikan hasil, kesalahan atau ID transaksi.

- Integrasikan menu di [CLI](../src/vpn_manager/cli.py) dengan modul tampilan Python. Gunakan kembali jalur layanan dan [pemeriksaan admin](../src/vpn_manager/admin.py). Jangan menggandakan logika jaringan, menjalankan Gum sebagai root atau mengubah hak pemilik dan agen.
- Gunakan data terstruktur dan ID asli, jangan mengurai tabel terminal atau menjalankan teks pilihan lewat shell. Pastikan tindakan masih sesuai dengan target ketika daftar berubah. Hormati kunci transaksi dan izin admin.
- Gum hanya diperlukan untuk `vpn menu`. Jika Gum tidak ada atau terminal tidak interaktif, keluar dengan petunjuk CLI tanpa memasang program otomatis. Pertahankan perilaku `vpn` tanpa argumen, JSON v1 satu objek tanpa dialog, kode keluar 0–4 dan CLI mandiri.
- Tanpa daemon, database, API web atau pemantauan terus-menerus. Jangan membuka atau mengubah konfigurasi 1Browser.

### Kesiapan fungsi

Acuan perintah pada [versi dasar 8c38108](https://github.com/milyarderpro/vpnku/blob/8c38108e38b8faee1b54b45931ab8127b8498b43/src/vpn_manager/arguments.py). Cocokkan kembali dengan versi rilis saat implementasi dimulai.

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
| Gum dan Settings | Menu belum diimplementasikan. Settings opsional. |

### Urutan setelah rilis

| Tahap usulan | Hasil |
|---|---|
| 5 | Public Access tersedia di CLI. Pilihan mode di Gum direncanakan pada 7A |
| 6 | Private Key Manager, pemakaian bersama, impor fleksibel dan pergantian lokasi |
| 7A | Beranda Gum, profil, VPN utama, proxy dan autostart |
| 7B | Impor, Private keys, Exclude dan Diagnostics |
| 8 | Penyempurnaan berdasarkan kebutuhan, termasuk Settings bila diperlukan |

Gunakan satu branch dan satu PR untuk 7A dan 7B. Jadwal ini tidak mengubah cakupan rilis yang sedang disiapkan. Saat implementasi dimulai, pakai satu checklist di plan. Uji alur dengan data tiruan untuk daftar kosong, layar sempit, pilihan berubah, pembatalan, izin ditolak, status sibuk, operasi bersamaan, Gum tidak tersedia dan JSON tanpa dialog. Pastikan dua format impor mengikuti keputusan key dan konflik yang sama dengan CLI. Gunakan kembali bukti jaringan yang masih berlaku. Jangan mengulang uji boot hanya karena perubahan tampilan.
