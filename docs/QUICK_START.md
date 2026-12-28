# Mulai pakai VPN Manager

## 1. Pasang di Ubuntu 24.04

Gunakan akun pemilik yang punya akses sudo. [Instalasi satu perintah](../README.md#instalasi) mengambil rilis stabil terbaru. Untuk memasang dari source, unduh repo dahulu jika belum punya salinan.

```bash
sudo apt update && sudo apt install git && git clone https://github.com/milyarderpro/vpnku.git "$HOME/vpnku"
```

Jalankan dari folder proyek (`cd ~/vpnku` untuk contoh di atas).

```bash
sudo apt update
sudo apt install python3 python3-rich iproute2 wireguard-tools nftables microsocks curl
bash scripts/install.sh
vpn doctor
```

**Sebelum memperbarui dari v1.3.0**, catat profil yang boleh berbagi IP. Setelah pembaruan, pilih Off lagi pada profil tersebut. Baca [dampak Auto Resolve pada sesi aktif](#auto-resolve-duplicate-ip).

Installer menyalin program dan unit layanan, lalu mendaftarkan akun pemilik. Gunakan `vpn update` untuk mengambil rilis stabil. Untuk memperbarui dari folder proyek, jalankan lagi `bash scripts/install.sh`. Konfigurasi dan port tersimpan tetap dipakai. Layanan yang sedang berjalan memuat worker baru pada penyambungan berikutnya. Lihat [verifikasi setelah pembaruan](TESTING.md#verifikasi-setelah-pembaruan-di-pc-uji) jika ingin menguji perubahan pada profil aktif. `vpn doctor` memberi tahu paket yang masih kurang dan menampilkan ringkasan jaringan. Kalau ringkasan firewall belum terbaca dan kamu perlu melihatnya, jalankan `sudo vpn doctor`.

Mulai v1.2.1, installer menunggu hingga 30 detik jika VPN sedang sibuk. Jika waktu habis, tunggu proses selesai lalu ulangi pembaruan tanpa menghapus lock atau menghentikan VPN. [Catatan rilis](RELEASE_NOTES_V1.2.1.md)

Jika source yang terpasang lebih baru dari rilis stabil, tunggu rilis yang sesuai sebelum menjalankan `vpn update`. Cek versi dengan `vpn --version`. [Catatan v1.3.1](RELEASE_NOTES_V1.3.1.md)

### Membaca tampilan terminal

| Perintah | Yang ditampilkan |
|---|---|
| `vpn status` | Ringkasan kesehatan dan IP tiap profil |
| `vpn status --host-ip` | Ringkasan ditambah IPv4 komputer saat ini |
| `vpn list` | Profil tersimpan, status antarmuka VPN utama, dan status layanan tunnel profil tambahan |
| `vpn proxy list` | Alamat SOCKS5 siap salin dan status layanan proxy |
| `vpn info vpn01` atau `vpn status --verbose` | Detail koneksi, waktu lokal dan alasan bila belum siap |
| `vpn logs vpn01` | Hingga 12 kejadian terbaru menurut waktu lokal |
| `vpn logs vpn01 --verbose` | Semua kejadian tersaring dari 100 catatan terakhir tiap layanan, termasuk tanggal |

`Active` pada `vpn list` menunjukkan antarmuka VPN utama naik atau layanan tunnel profil tambahan berjalan. Periksa `vpn status` untuk kesehatan koneksi atau `vpn ready vpn01 --unique` untuk kesiapan dengan IP unik. Gunakan `--no-color` untuk mematikan warna. Keluaran yang dialihkan ke berkas otomatis tanpa warna. Agen tetap memakai `--json`.

### Menu interaktif

Mulai v1.1.1, Simple Installer dan `vpn update` memakai Gum 0.17 atau lebih baru yang tersedia. Jika perlu, installer mengambil Gum 0.17.0 resmi untuk Ubuntu 24.04 amd64 atau arm64, memverifikasi SHA-256 lalu memasangnya di direktori privat VPN Manager. `vpn uninstall` membersihkan salinan privat tersebut.

Jalankan `vpn doctor` tanpa sudo untuk melihat status dan versi Gum. Jika pengunduhan atau verifikasi gagal, periksa koneksi ke GitHub lalu ulangi perintah pemasangan atau pembaruan. Instalasi dari source, v1.1.0, dan arsitektur lain memerlukan Gum yang kompatibel untuk membuka menu. [Rilis resmi Gum](https://github.com/charmbracelet/gum/releases)

Jalankan `vpn menu` dari SSH atau terminal XFCE sebagai pemilik VPN Manager tanpa sudo. Gunakan ↑/↓ untuk berpindah, Enter untuk memilih dan Esc untuk kembali atau keluar. Pilih profil dari beranda atau gunakan **Refresh** untuk mengambil status baru. Tambahkan `--no-color` bila perlu. Gum bersifat opsional untuk CLI biasa dan otomasi JSON.

Mulai v1.3.1, **Status** membuka rincian dan **Logs** langsung menampilkan log profil. Setelah Connect, Disconnect, atau Restart, kursor kembali ke Status. Pilih **Location** atau **Private key** untuk membuka pemilih, lalu tinjau **Apply** saat offline atau **Apply & reconnect** saat online. **Stop proxy** meminta konfirmasi.

Pada profil tambahan, Enter pada **Autostart** membalik On atau Off. Bila tertulis Unarmed, pilih Enable atau Disable. Baris **Auto Resolve** menunjukkan nilai dan fase saat aktif. Enter saat On mematikan fitur. Saat Off, baca dampaknya dan pilih **Turn On** untuk mengaktifkan.

- **Import profile** membuka folder `~/VPN-Manager/configs/`. Gunakan **Enter file or folder path** untuk memilih file lain. Di **Review & Save**, pilih langsung ID, label atau port untuk mengeditnya. Setelah disimpan, profil baru disorot di beranda. Pilih **Save** untuk menyimpan atau **Save & Connect** untuk mencoba menyambungkan. Profil tetap tersimpan jika koneksi gagal. Pilih **Cancel** untuk membatalkan impor beserta key baru yang sedang disiapkan, atau Esc untuk kembali satu langkah.
- **Private keys** membuka daftar key dan profil yang merujuknya. Masukkan key lewat isian tersembunyi. Saat impor meminta key, **Add private key** dan **Rename saved key** bisa dipakai dari pemilih key. Gunakan **Private key** dari layar profil untuk memasang key pada profil yang sudah ada.
- **Exclude** mengelola aturan aplikasi, IPv4 dan subnet. Direct memakai IP asli. Bila layar menampilkan hitung mundur, periksa koneksi yang terdampak, lalu pilih **Save** atau **Restore**.
- **Diagnostics** menampilkan kesehatan VPN, cek IP publik dan duplikat, dependensi, daftar SOCKS5 serta log tersaring.

Pada **Main VPN → Public Access**, coba login baru sebelum memilih **Save**. Pilih **Restore** untuk mengembalikan mode sebelumnya. Jika terminal ditutup sebelum keputusan pada Public Access atau Exclude, timer pemulihan tetap berjalan. [Contoh layar dan alur menu](GUM.md)

## 2. Impor konfigurasi dan sambungkan

Unduh konfigurasi WireGuard dari provider. Untuk dua koneksi aktif bersamaan, gunakan kunci klien yang berbeda. Pilih port bebas mulai dari 1024 sampai 65535. Nama profil memakai maksimal 11 huruf kecil, angka atau tanda hubung. Gunakan `vpn` dari akun pemilik tanpa menambahkan sudo.

```bash
vpn import ~/Downloads/new-york.conf vpn01 --label "New York" --port 1081
vpn import ~/Downloads/miami.conf vpn02 --label "Miami" --port 1082
vpn up vpn01
vpn up vpn02
vpn status
vpn ready vpn01 --unique --json
vpn ready vpn02 --unique --json
```

Nama dan port di atas adalah contoh. Kalau sudah impor tanpa port, atur lewat `vpn proxy add vpn01 1081`, lalu sambungkan dengan `vpn up vpn01` atau nyalakan proxy dengan `vpn proxy start vpn01` kalau tunnel sudah aktif.

Gunakan informasi dari `vpn status` untuk melihat IP tunnel, IP lewat proxy, DNS, status perlindungan dan duplikat. Untuk pekerjaan yang membutuhkan dua IP berbeda, tunggu sampai kedua perintah `ready --unique` memberi `"ready": true`. Layanan cek IP HTTPS yang sedang bermasalah bisa membuat IP belum terverifikasi. `vpn check --duplicates` mengembalikan kode 1 jika IP duplikat atau ada IP profil aktif yang belum terverifikasi. Gunakan `vpn status --host-ip` jika ingin mengukur IPv4 publik host lewat HTTPS ke `api.ipify.org`. Mode jaringan yang ditampilkan `vpn status` adalah pengaturan. Hasil pengukuran IP ditampilkan terpisah. Periksa `vpn logs vpn01` bila layanan gagal menyala.

### Impor dengan atau tanpa `PrivateKey`

- Jika `.conf` sudah berisi `PrivateKey` valid, gunakan `vpn import FILE PROFIL` seperti biasa. VPN Manager memakai key tersimpan yang memiliki public key klien yang sama, atau menyimpan key baru bersama profil. Nama otomatis berasal dari nama profil.
- Jika `PrivateKey` tidak ada, kosong, atau berisi `<insert_your_private_key_here>`, jalankan `vpn import FILE PROFIL` di terminal untuk memilih key tersimpan, menambah key lewat input tersembunyi, atau membatalkan. Pilihan juga bisa ditentukan langsung dengan `--key NAMA` atau `--new-key NAMA`.
- Untuk skrip atau `--json`, gunakan konfigurasi lengkap atau `--key NAMA`. Penambahan key membutuhkan terminal interaktif. Konfigurasi rusak, kolom ganda, atau pilihan key tambahan saat file sudah berisi key valid ditolak.

```bash
vpn import ~/Downloads/singapore.conf vpn03 --key vpn01 --port 1083 --json
vpn import ~/Downloads/tokyo.conf vpn04 --new-key tokyo --port 1084
```

Impor menyimpan profil dalam keadaan offline dan membiarkan file sumber apa adanya. Profil tetap bisa dipakai setelah file sumber dipindah atau dihapus. Beberapa profil boleh merujuk satu key. Aktivasi, autostart dan reconnect menolak konflik dengan profil lain yang masih memakai key itu, termasuk VPN utama. Untuk berpindah profil dengan key yang sama, hentikan profil yang sedang memakai key dengan `vpn down PROFIL`, lalu jalankan `vpn up PROFIL_TUJUAN`.

### Kelola private key

```bash
vpn keys add office
vpn keys list
vpn keys info office --json
vpn keys rename office work
vpn keys delete work
```

`add` memakai input tersembunyi dan menampilkan nama yang sudah ada jika public key klien cocok. Nama key memakai maksimal 32 huruf, angka, tanda hubung atau garis bawah. Daftar dan detail menampilkan nama, identitas public key klien dan profil yang merujuk. `rename` mempertahankan referensi dan koneksi. `delete` hanya menerima key tanpa referensi profil atau catatan pemulihan.

Saat upgrade, installer memigrasikan penyimpanan profil lama beserta salinan pemulihan secara atomik. Publikasi gagal sebelum penyimpanan ditukar akan mempertahankan berkas lama. Jika upgrade terganggu, jalankan ulang installer. Migrasi berjalan tanpa mengaktifkan ulang tunnel dan mempertahankan label, port SOCKS5, pilihan autostart, VPN utama, Exclude, serta mode Public Access yang tersimpan.

## 3. Atur dan verifikasi 1Browser secara manual

Buka pengaturan proxy bawaan profil uji yang ingin kamu pakai. Pilih **SOCKS5** dan masukkan alamat serta port berikut sesuai profil. Kolom pengguna dan kata sandi proxy bisa dikosongkan.

| Profil 1Browser | Alamat | Port contoh |
|---|---|---|
| M1 | `127.0.0.1` | `1081` |
| M2 | `127.0.0.1` | `1082` |

Selesaikan [uji manual 1Browser](TESTING.md#pengujian-manual-1browser-oleh-pengguna). Uji alamat IP saja belum memeriksa jalur WebRTC, IPv6, DNS atau UDP/QUIC. Perlindungan Tahap 1 berlaku pada trafik yang dikirim aplikasi lewat SOCKS5.

## 4. Putuskan, pulihkan atau ganti konfigurasi

| Kebutuhan | Perintah |
|---|---|
| Putuskan satu profil dan proxy | `vpn down vpn01` |
| Putuskan proxy saja | `vpn proxy stop vpn01` |
| Nyalakan kembali proxy | `vpn proxy start vpn01` |
| Bangun ulang tunnel dan proxy | `vpn restart vpn01` |
| Lihat IP dan DNS | `vpn ip vpn01` |
| Cari IP duplikat | `vpn check --duplicates` |
| Ubah label | `vpn label vpn01 "Lokasi baru"` |
| Ganti lokasi profil tambahan | `vpn change-location vpn01 ~/Downloads/lokasi-baru.conf --dry-run` |
| Ganti key profil tambahan | `vpn change-key vpn01 work --dry-run` |
| Lihat profil dan port | `vpn list`, `vpn info vpn01`, `vpn proxy list` |
| Hapus satu profil | `vpn delete vpn01` |
| Lihat bantuan | `vpn --help` |

### Ganti lokasi atau private key

```bash
vpn change-location vpn01 ~/Downloads/tokyo.conf --dry-run
vpn change-location vpn01 ~/Downloads/tokyo.conf --keep-key --label "Tokyo" --apply
vpn change-key vpn01 work --apply
```

`change-location` memakai server dari file baru dan membiarkan file sumber apa adanya. Jika key di file kosong, hilang, placeholder, atau cocok dengan key profil, key sekarang dipakai otomatis. Jika key berbeda, pilih `--keep-key`, `--use-file-key`, atau `--key NAMA` untuk key tersimpan. `change-key` memilih key tersimpan sambil mempertahankan server. Key lama tetap tersedia di `vpn keys list`.

Kedua perintah mempertahankan nama profil, label kecuali diganti, port SOCKS5, permintaan proxy, autostart, dan status reconnect. Profil offline tetap offline. Untuk profil online, `--apply` menampilkan ringkasan dan meminta persetujuan sebelum menyambung ulang. Untuk skrip dan `--json`, ambil nilai `confirmation` dari `--dry-run --json` lalu gunakan `--apply --confirm TOKEN` dengan pilihan yang sama. Jika kondisi berubah, ulangi pratinjau. Konflik key aktif ditolak sebelum koneksi dihentikan. Penggantian ini berlaku untuk profil tambahan.

`vpn replace vpn01 ~/Downloads/lokasi-baru.conf` tetap menerima konfigurasi lengkap dan langsung menjalankan penggantian seperti sebelumnya. Ketiga perintah memakai cadangan konfigurasi dan mencoba memulihkan koneksi lama beserta proxy jika penggantian gagal. Jika pemulihan belum selesai, cari `replacement_pending` lewat `vpn list --json`, periksa `vpn logs vpn01`, lalu gunakan `vpn down vpn01` untuk memulihkan konfigurasi dan menghentikan profil sebelum `vpn up vpn01`. Key lama dan key pengganti tetap dilindungi dari penghapusan selama catatan pemulihan ada.

## 5. Pemulihan lokal Tahap 2A

Mulai di VM uji terpisah. Instalasi biasa tidak mengaktifkan layanan boot. Pratinjau tersedia tanpa aktivasi. Tes yang mengubah penanda akan ditolak jika layanan pemulihan boot belum diaktifkan secara terpisah di VM. Jangan mengaktifkannya di PC kerja. Perintah ini hanya mengubah penanda privat di /var/lib/vpn-manager/. Belum ada pemulihan rute, firewall atau VPN utama.

1. Lihat pratinjau dengan `vpn recovery test --dry-run`.
2. Jalankan `vpn recovery test` dan simpan ID yang muncul. Timer dipasang sebelum penanda diubah.
3. Pilih satu tindakan. Gunakan `vpn confirm ID` untuk mempertahankan perubahan atau `vpn rollback ID` untuk membatalkannya. Tanpa konfirmasi, timer dijadwalkan memulihkan kondisi awal setelah 180 detik.
4. Jika ID hilang atau timer bermasalah, dari console lokal jalankan `vpn recovery emergency`. Bila systemd tidak tersedia, pemilik dengan akses root dapat menjalankan `sudo /usr/local/libexec/vpn-manager-admin recovery emergency`. Periksa kembali pratinjau. Jika gagal, pertahankan berkas recovery.json dan periksa penyimpanan sebelum mencoba lagi.

Pemulihan jaringan di versi mendatang dapat mengembalikan IP asli. Pada 2A yang dipulihkan hanya penanda uji.

## 6. Lihat pratinjau VPN utama

VPN utama memerlukan `nftables.service` yang absen atau sudah di-mask permanen dan inactive.
Status disabled masih mengizinkan unit dijalankan. Konfigurasi bawaan Ubuntu dapat
mengosongkan seluruh ruleset saat dimuat, dan penghentian unit juga dapat mengosongkannya.
Jika mesin mengandalkan unit tersebut untuk memuat firewall, pertahankan konfigurasi awal
dan gunakan profil VPN terisolasi.

Pratinjau dan aktivasi memerlukan gateway default pada prefiks LAN privat yang
terhubung langsung ke uplink. Jika VPN utama sudah terkonfigurasi, installer memeriksa
layanan firewall dan mencocokkan gateway dengan prefiks LAN yang tersimpan untuk boot.
Jika pengecekan gagal, installer mempertahankan instalasi lama. Pembaruan rule berlaku
saat guard berikutnya dipasang kembali, misalnya lewat `vpn restart vpnmain` di lab
atau saat boot dengan perlindungan aktif.

Pilih profil WireGuard yang diimpor tanpa port SOCKS5. Ganti `vpnmain` dengan nama profil tersebut.

```bash
vpn main vpnmain --dry-run
vpn main vpnmain --dry-run --json
```

Pratinjau menampilkan dampak yang direncanakan pada trafik umum, DNS, IPv6, Docker bridge, SSH, Tailscale, dan proxy. Gunakan `--verbose` untuk melihat hasil pemeriksaan setempat. Di JSON, `"preview_state": "available"` berarti pemeriksaan pratinjau tidak menemukan penghalang. Hasil ini belum membuktikan perlindungan saat VPN aktif atau putus.

Mulai v1.3.0, pratinjau aktivasi pertama menampilkan **Kill Switch Off** (`"kill_switch": "off"` di JSON v1). Hasil aktivasi menampilkan pilihan itu di `main_vpn.kill_switch`. Saat tunnel utama mengalami gangguan, jaringan bawaan dan IP publik asli bisa digunakan. Aktivasi dan restart terencana tetap memakai guard selama pergantian. Setelah aktivasi dikonfirmasi, gunakan `vpn kill-switch vpnmain on` jika trafik umum perlu diblokir selama gangguan.

Pratinjau memeriksa unit nftables dan ruleset yang sedang dimuat, dependensi recovery boot, stub systemd-resolved, transport profil yang sedang berjalan dan `rp_filter` pada uplink yang dikenali. Jika private key sedang dipakai profil lain, pratinjau diblokir dan menyebut nama profil tersebut. Konflik rute, penanda pemulihan dan tujuan Direct aktif juga bisa memblokir. Saat endpoint berstatus `hostname`, pemeriksaan DNS dan rute numeriknya masih perlu dilakukan. `--apply` mengulang pemeriksaan sebelum membuat transaksi.

### Persiapan VPS dari konsol

Pemeriksaan baca-saja bisa dilakukan sekarang. Lakukan perubahan unit di lab dahulu. Untuk produksi, tunggu sampai bukti lab dan persetujuan pemilik tersedia. Pakai konsol provider dengan sudo, pertahankan sesi SSH dan Remmina melalui Tailscale, lalu catat kondisi awal untuk pemulihan. [Syarat aktivasi VPS](ROADMAP_VPS.md#08-verifikasi-sebelum-aktivasi-vpn-utama)

1. Jalankan pemeriksaan baca-saja ini dari akun pemilik. Simpan hasil di terminal lokal.

   ```bash
   vpn main vpnmain --dry-run --json
   vpn exclude list
   systemctl show -p LoadState -p ActiveState -p UnitFileState \
     nftables.service vpn-manager-recovery-boot.service
   systemctl list-dependencies --reverse --all nftables.service
   sudo ufw status verbose
   sudo nft list ruleset
   ```

   Untuk endpoint hostname, ambil nama saja dari baris `Endpoint` pada berkas impor. Gunakan `getent ahosts NAMA_HOST`, lalu `ip -j -4 route get fibmatch IP_ENDPOINT` untuk alamat IPv4 atau `ip -j -6 route get fibmatch IP_ENDPOINT` untuk IPv6. Perlu ada alamat yang memakai uplink fisik melalui tabel `main` dan berada di luar tujuan Direct aktif. Aktivasi memakai alamat pertama hasil resolusi yang punya rute yang cocok, lalu memeriksa konflik Direct sebelum memasang timer. Cek lagi bila hasil DNS bisa berubah. Mulai dengan daftar tujuan Direct aktif kosong untuk verifikasi VPN utama pertama.

   Untuk kasus VPS ini, lanjut ke persiapan unit hanya jika alasan yang tersisa adalah status `nftables.service` dan `recovery_boot`. Jika ada kegagalan lain, selesaikan penyebabnya dulu. Login SSH alternatif dari IP publik bisa memicu blokir `ssh` bila sesinya masih aktif. Tutup sesi itu setelah memastikan konsol independen tersedia. Pertahankan jalur SSH dan XRDP Tailscale.

2. Pastikan `nftables.service` benar-benar `inactive` dan `disabled` serta tidak dibutuhkan untuk memuat firewall host. Mask unit secara permanen dari konsol dengan `sudo systemctl mask nftables.service`. Periksa `LoadState=masked`, `UnitFileState=masked`, `ActiveState=inactive`, status UFW sama dengan awal, dan sesi admin baru berhasil. Backend `iptables-nft`, UFW, Docker dan Tailscale bisa punya aturan aktif sendiri. Biarkan konfigurasi dan ruleset tetap utuh. Hindari `mask --now`, `start`, `stop`, `restart`, `reload` dan `nft -f /etc/nftables.conf`.

   Jika langkah gagal, berhenti. Jika mask sempat terpasang dan perlindungan VPN utama belum aktif, kembalikan dari konsol dengan `sudo systemctl unmask nftables.service`. Verifikasi lagi status awal `disabled` dan `inactive`, UFW, SSH dan XRDP.

3. Jalankan `sudo systemctl enable vpn-manager-recovery-boot.service` dari konsol. Gunakan `enable` saja. Ulangi `vpn main vpnmain --dry-run --verbose`. `recovery_boot` harus siap dan preview harus `available`. Unit boleh tetap `inactive` pada boot ini. Jika gagal, cek `systemctl cat vpn-manager-recovery-boot.service` dan `systemctl show -p Requires network-pre.target systemd-networkd.service NetworkManager.service`. Versi unit harus sesuai instalasi dan memiliki dependensi untuk ketiganya.

   Jika enable perlu dibatalkan dan perlindungan utama belum aktif, jalankan `sudo systemctl disable vpn-manager-recovery-boot.service` dari konsol dan pastikan kembali `disabled` dan `inactive`. Jika persiapan dibatalkan sepenuhnya, pulihkan juga mask seperti di langkah 2. Timer 180 detik hanya memulihkan transaksi aplikasi. Setelah transaksi aktif, selesaikan rollback atau lepas guard dari konsol sebelum membatalkan kedua perubahan systemd.

### Aktivasi dan pemulihan di VM uji

Gunakan bagian ini hanya di VM Ubuntu terpisah yang disetujui. Siapkan console lokal, resolver stub systemd-resolved, dan unit pemulihan boot yang diaktifkan terpisah untuk VM itu. NetworkManager dan systemd-networkd harus menunggu guard berhasil. Jika gagal, unit tidak meminta mode darurat. Gunakan console lokal untuk memeriksa `systemctl status vpn-manager-recovery-boot.service` dan jurnalnya. Perbaiki penyebab kegagalan sebelum mencoba kembali. Pembaruan menambahkan dependensi kedua pengelola jaringan hanya bila guard sebelumnya sudah diaktifkan lewat `network-pre.target`.

Saat VPN utama aktif, `vpn status --host-ip` mengukur IPv4 host tanpa mengikat antarmuka, lalu membandingkannya dengan IPv4 tunnel. JSON `host_ip_check.state` berisi `verified` bila keduanya cocok, `mismatch` bila berbeda dan `failed` bila salah satu tidak terverifikasi. Dua hasil terakhir memberi kode keluar 1. IP host yang terukur tetap ditampilkan. Jika guard aktif dan tunnel turun, pemeriksaan host dilewati. Jika statusnya Default network, pemeriksaan mengukur IP bawaan. Jika status utama berubah selama pemeriksaan atau waktu pemulihan tersisa kurang dari 30 detik, perintah bisa berhenti dengan kode 4 sebelum mengukur IP host. Jangan konfirmasi transaksi bila hasilnya belum cocok.

Pemeriksaan guard memerlukan `unshare --net` dari util-linux dan nftables. VPN Manager
memeriksa tabel guard utama dan tabel DNS keluaran yang terpisah. Jika salah satu
tabel hilang, aturannya berbeda, atau namespace pembanding gagal dibuat, perlindungan
dilaporkan `unverified`. Gunakan konsol untuk memeriksa perlindungan sebelum menyambungkan kembali.

1. Siapkan konsol dan klien admin sebelum menjalankan `vpn main vpnmain --dry-run`. Jika `available`, jalankan `vpn main vpnmain --apply` dan simpan ID. Batas 180 detik mulai saat timer dipasang, sebelum perintah selesai.
2. Pertahankan sesi admin awal. Segera jalankan `vpn status --host-ip --json`. Harapkan `main_vpn.protection=active`, `connection=verified`, `dns_check=passed` dan `host_ip_check.state=verified`. Dalam hasil yang sama, periksa `profiles` untuk kedua SOCKS5. Masing-masing harus `healthy`, `uniqueness=verified` dan `proxy_public_ip` cocok dengan `tunnel_public_ip` miliknya. Buka SSH baru tanpa multiplexing (`ssh -o ControlMaster=no -o ControlPath=none` dengan tujuan Tailscale) dan lakukan login XRDP baru melalui IP Tailscale dari Remmina. Jalankan `vpn confirm ID` hanya jika semua lulus dalam waktu yang tersisa. Jika gagal atau waktu mepet, gunakan `vpn rollback ID` dari konsol atau tunggu timer. Kalau ID hilang atau pemulihan perlu diulang, gunakan `vpn recovery emergency`. Periksa kembali akses, IP awal dan proxy. Pemulihan dapat menampilkan IP publik asli.
### Kendali VPN utama

Mulai v1.2.0, **Disconnect · use original IP** pada Gum atau `vpn down vpnmain` mengembalikan internet bawaan, termasuk saat Kill Switch disetel On. Pilihan Kill Switch tetap tersimpan dan berlaku saat sambungan yang masih diminta mengalami gangguan. Untuk kembali memakai VPN, pilih **Connect** atau jalankan `vpn up vpnmain`.

Upgrade mempertahankan pilihan Kill Switch yang tersimpan. Konfigurasi lama tanpa nilai Kill Switch tetap memakai **On**.

| Perintah | Hasil |
|---|---|
| `vpn down vpnmain` | Putus manual, kembali ke rute dan DNS bawaan, pakai IP asli, dan jeda retry. |
| `vpn up vpnmain` | Sambungkan memakai lokasi dan key tersimpan. |
| `vpn restart vpnmain` | Sambungkan ulang dengan perlindungan tetap berlaku selama pergantian. |
| `vpn kill-switch vpnmain status` | Lihat pilihan Kill Switch dan jaringan yang sedang dipakai. |
| `vpn kill-switch vpnmain off --allow-direct` | Izinkan IP asli saat VPN gagal. |
| `vpn kill-switch vpnmain on` | Blokir trafik umum saat VPN gagal. |
| `vpn change-location vpnmain ~/Downloads/tokyo.conf --dry-run` | Pratinjau penggantian lokasi. |
| `vpn change-key vpnmain work --dry-run` | Pratinjau penggantian key di lokasi yang sama. |

Setelah perubahan online disetujui, timer pemulihan menjaga konfigurasi sebelumnya sampai koneksi dan IP host terverifikasi. Gunakan alur `--apply` dan token konfirmasi yang sama dengan profil tambahan. Saat offline, perubahan disimpan untuk Connect berikutnya. `vpn recovery release --allow-direct` melepas konfigurasi utama dan sesi Direct. Gunakan `vpn down vpnmain` untuk pemutusan rutin dengan konfigurasi tersimpan.

VPN utama mendukung Docker bridge yang sudah dikenali saat aktivasi dan Tailscale mesh dengan rute yang dikenali. Bridge Docker yang baru dibuat setelah aktivasi dapat kehilangan konektivitas karena rute baliknya belum disimpan. Dengan Public Access Automatic, rute bridge baru juga bisa membuat verifikasi saat Connect atau restart terjadwal gagal. Siapkan bridge sebelum aktivasi VPN utama. Pengenalan bridge baru secara otomatis masuk backlog. Aktivasi ditolak untuk exit node atau rute subnet Tailscale, akses admin aktif yang jalur baliknya belum bisa dipastikan, serta profil aktif yang masih memakai transport WireGuard versi lama. Proxy yang sudah memakai transport baru punya jalur mandiri. Jika DNS tertahan, sambung ulang proxy yang sudah pernah aktif bisa memakai alamat endpoint terakhir.

### Public Access untuk IPv4

Pada instalasi baru, **Automatic** ikut dalam pratinjau, aktivasi, dan rollback VPN utama. Dengan mode ini, balasan layanan TCP dan UDP lokal yang sudah dapat dijangkau lewat NAT provider dan diizinkan firewall kembali melalui uplink IPv4 privat. Anda cukup mengaktifkan VPN utama. Trafik baru dari VPS tetap mengikuti kebijakan VPN utama dan aturan Direct yang sudah Anda pilih.

- **Automatic** berlaku untuk layanan yang sudah dapat dijangkau tanpa memasukkan IP, port, atau nama layanan.
- **Restricted** memakai izin SSH dan XRDP per layanan dari Tahap 5B. Jika Anda berpindah mode saat perlindungan utama dikonfigurasi, izin tersimpan bisa digunakan lagi saat kembali ke Restricted.
- **Disabled** mematikan pengecualian balasan publik. Akses LAN dan Tailscale tetap mengikuti pengaturan VPN utama.

Upgrade mempertahankan mode yang tersimpan. Instalasi lama dengan izin 5B aktif terbaca sebagai Restricted dan instalasi tanpa izin publik tetap Disabled. Gunakan Tailscale atau konsol provider untuk mengubah mode atau mengaktifkan VPN utama. Jika pratinjau melaporkan jalur balik SSH atau XRDP yang belum terverifikasi, lakukan perubahan dari jalur cadangan setelah sesi publik tersebut ditutup.

```bash
vpn public-access show
vpn public-access set automatic --dry-run
vpn public-access set automatic --apply
vpn confirm ID       # Setelah akses baru dan perlindungan terverifikasi
vpn rollback ID      # Alternatif konfirmasi jika pemeriksaan gagal
```

Ganti `automatic` dengan `restricted` atau `disabled` untuk memilih mode lain. Tanpa VPN utama yang dikonfigurasi, perintah mengubah pilihan untuk aktivasi berikutnya. Dengan perlindungan aktif, perintah mengubah mode saat ini dan pilihan berikutnya. `--apply` memberi ID jika ada perubahan dan waktu pemulihan 180 detik. Gunakan `--json` untuk keluaran JSON v1.

Untuk instalasi baru, `vpn main vpnmain --dry-run` menampilkan Automatic. Jalankan `vpn main vpnmain --apply`, periksa koneksi masuk baru dari luar dan akses Tailscale atau konsol, lalu konfirmasi transaksi aktivasi. Port publik, pemetaan NAT, listener, dan firewall tetap dikelola pemilik. Jika provider atau firewall memblokir layanan, periksa jalur tersebut sebelum mengaktifkan VPN.

Automatic memerlukan satu rute default IPv4 yang terverifikasi melalui gateway privat dan alamat lokal yang sudah terpasang di uplink. UDP harus membalas dari alamat dan port lokal yang cocok dengan paket masuk. Layanan UDP pada alamat wildcard perlu mempertahankan alamat tujuan paket saat membalas. Perlindungan DNS tetap memblokir pengecualian ke port tujuan DNS yang dilindungi. IPv6 publik, gateway publik langsung, serta penerusan ke kontainer atau host lain berada di luar cakupan.

Jika alamat lokal berubah dalam subnet uplink yang sama, gunakan kembali pratinjau dan apply mode Automatic dari jalur cadangan untuk memuat alamat baru. Perubahan uplink atau subnet membutuhkan pratinjau aktivasi VPN utama yang baru.

### Akses admin publik IPv4 opsional

Di mode Restricted, gunakan alamat dan port **listener lokal** serta IPv4 sumber yang terlihat di VPS. Gunakan alamat dan port **publik provider** saat membuka sesi dari klien. Pastikan provider sudah memetakan layanan melalui DNAT dengan alamat sumber klien tetap terlihat di VPS.

Contoh ini memakai `eth0` dan alamat dokumentasi. Ganti semua nilai dengan hasil pemeriksaan sendiri. Ulangi `--source` untuk menambahkan sumber. Menjalankan `enable` lagi mengganti izin layanan tersebut.

```bash
vpn public-admin list
vpn public-admin enable ssh --interface eth0 --local 10.0.2.15 --port 22 --source 198.51.100.7 --dry-run
vpn public-admin enable ssh --interface eth0 --local 10.0.2.15 --port 22 --source 198.51.100.7 --apply
vpn public-admin enable xrdp --interface eth0 --local 10.0.2.15 --port 3389 --source 198.51.100.7 --dry-run
vpn public-admin enable xrdp --interface eth0 --local 10.0.2.15 --port 3389 --source 198.51.100.7 --apply
```

Selesaikan satu transaksi sebelum melanjutkan ke layanan lain. Dalam 180 detik, coba login baru dari sumber yang disetujui dan periksa sesi Tailscale. Jalankan `vpn confirm ID` bila lolos atau `vpn rollback ID` untuk memulihkan izin sebelumnya. Gunakan `vpn public-admin disable ssh --dry-run`, lalu ganti dengan `--apply` untuk mencabut SSH. Ganti `ssh` dengan `xrdp` untuk mencabut XRDP. Jalankan pencabutan dari Tailscale atau konsol. Perintah `list`, `enable` dan `disable` mendukung `--json`.

Izin merutekan balasan TCP dari listener SSH atau XRDP yang cocok. Sumber Restricted yang bertumpang tindih dengan tujuan Direct ditolak. Izin yang sudah dikonfirmasi mengikuti perlindungan utama saat tunnel putus dan saat boot. `vpn recovery release --allow-direct` menghapus izin per layanan bersama perlindungan utama.

## 7. Direct di VM uji

Untuk aturan aplikasi dengan profil bawaan dan menu XFCE, ikuti [panduan Exclude App](EXCLUDE_APP.md). Bagian di bawah menjelaskan tujuan IP/subnet dan Direct dengan profil sementara.

**Direct memakai IP publik asli.** Gunakan hanya pada VM uji yang disetujui. Instalasi dan pembaruan tidak menambahkan aturan. Aturan tersimpan di `/var/lib/vpn-manager/exclusions.json`. Sebelum perlindungan utama dikonfigurasi, perubahan hanya disimpan. Periksa daftar sebelum mengaktifkan VPN utama.

```bash
vpn exclude add ip 203.0.113.10
vpn exclude add subnet 192.168.1.0/24
vpn exclude list
vpn exclude list --json
vpn exclude disable 03
vpn exclude enable 03
vpn exclude remove 02
```

Gunakan ID dari daftar. Bila muncul **ID transaksi** setelah menambah atau mengaktifkan tujuan, periksa akses admin, status, jalur tujuan dan proxy. Jalankan `vpn confirm ID_TRANSAKSI` dalam 180 detik sebelum perubahan berikutnya. Gunakan `vpn rollback ID_TRANSAKSI` untuk membatalkan atau tunggu timer. ID aturan tetap sama saat dinonaktifkan dan tidak dipakai ulang setelah dihapus.

Tujuan berlaku untuk trafik IPv4 host. DNS umum tetap dilindungi. Akses dengan nama bisa gagal saat tunnel mati. Docker bridge dan SOCKS5 tidak mendapat pengecualian tujuan. Akses LAN yang sudah diizinkan oleh kebijakan lokal tetap tersedia saat aturan Direct dihapus. Hindari mengecualikan alamat layanan cek IP karena hasil host dan tunnel bisa berbeda. IPv6 Direct ditolak. Maksimum 64 tujuan tanpa tumpang tindih dengan jumlah alamat setara satu `/8`, termasuk aturan nonaktif.

Tambahkan satu tujuan dulu. Dengan server uji yang kamu kendalikan, cek IP sumber yang diterima untuk alamat tujuan dan satu alamat di luar aturan. Tujuan harus melihat IP asli. Alamat kontrol harus melihat IP VPN utama. Untuk subnet, cek alamat di dalam dan di luar prefiks. Di lab, ulangi ketika tunnel turun. Tujuan Direct tetap bisa diakses memakai IPv4, sedangkan alamat kontrol harus gagal. Nonaktifkan atau hapus aturan, lalu pastikan sesi Direct lama berhenti dan koneksi baru kembali mengikuti VPN atau terblokir saat tunnel turun. Jalankan `vpn exclude list` untuk memastikan status aturan. Untuk transaksi yang belum dikonfirmasi, gunakan `vpn rollback ID_TRANSAKSI` atau tunggu timer.

Untuk subnet yang mencakup LAN fisik, koneksi lokal seperti SSH tetap mengikuti kebijakan LAN.

### Aplikasi

```bash
vpn exclude launch 01
vpn run direct chrome
```

Perintah pertama memakai aturan aplikasi aktif. Perintah kedua memberi izin sekali jalan tanpa mengubah daftar. Keduanya memakai peluncur CLI yang sama. Peluncur bawaan tetap memakai jalur biasa. Tutup sesi sebelumnya sebelum membuka sesi baru. Menonaktifkan atau menghapus aturan aplikasi yang aktif menghentikan sesi terkait. **Profil aplikasi sementara dihapus ketika layanan berhenti.** Simpan data penting di luar profil itu.

Peluncur memerlukan perlindungan utama yang sudah dikonfirmasi, termasuk saat tunnel diputus dengan `vpn down`. Jalankan dari terminal dalam sesi desktop pemilik. XFCE lewat XRDP memakai `DISPLAY` X11 sesi tersebut dan berkas autentikasi pribadi pemilik. Wayland memakai socket sesi pemilik. Hanya satu sesi Direct native `chrome`, `firefox`, `firefox-esr` atau `thunderbird` dapat berjalan. Snap dan skrip pembungkus ditolak. Peluncur memerlukan systemd, DNS IPv4 antarmuka fisik dari systemd-resolved, jaringan `198.18.255.248/30` yang kosong, dan IPv4 forwarding yang sudah tersedia. Firewall lain tetap bisa memblokir forwarding. VPN Manager tidak mengubah pengaturan forwarding global. Setelah aplikasi tutup, unit cleanup melepas namespace. Pencabutan aturan atau pelepasan perlindungan juga mengakhiri sesi Direct.

Target `chrome` membuka Google Chrome dari `/opt/google/chrome/chrome` dengan profil sementara. Tutup semua proses Chrome biasa sebelum memulai Chrome Direct dari terminal XFCE/XRDP. Setelah Chrome Direct terbuka, peluncur Chrome biasa tetap memakai VPN utama. Untuk aturan tersimpan, jalankan `vpn exclude add app chrome`, lalu `vpn exclude launch ID` dengan ID dari `vpn exclude list`.

Sebelum membuka aplikasi, peluncur menguji DNS dan HTTPS ke `api.ipify.org` dari namespace dan UID aplikasi. **Layanan ini akan melihat IP asli meski aplikasi kemudian gagal dibuka.** Di lab, cek IP asli dari aplikasi Direct yang terbuka dan cek IP VPN dari terminal biasa dengan `vpn status --host-ip`. Tutup aplikasi atau nonaktifkan aturannya, lalu periksa sesi dan namespace Direct sudah bersih.

Untuk Chrome dengan Docker iptables-nft, VPN Manager dapat menambah dua aturan sementara di akhir chain `FORWARD` jika susunan chain standar dikenali dan `DOCKER-USER` kosong atau hanya berisi `RETURN`. Aturan terbatas pada veth sesi, peer IPv4 `/32` dan uplink yang diverifikasi. Paket balik harus termasuk koneksi `ESTABLISHED,RELATED` pada arah balasan. Kebijakan global `FORWARD DROP` tetap berlaku dan firewall lain masih dapat menolak paket. Aturan milik sesi dihapus bersama namespace, termasuk saat peluncuran gagal. Jika probe DNS atau HTTPS gagal, Chrome tidak dibuka. [Bukti forwarding otomatis](TESTING.md#forwarding-otomatis-chrome-direct)

## 8. Autostart dan sambung ulang

Aktifkan boot hanya untuk profil yang kamu pilih. Untuk VPN utama, pilih setelah aktivasi dan konfirmasi berhasil.

```bash
vpn autostart vpn01 on
vpn autostart vpnmain on
vpn autostart vpnmain status --json
```

Saat boot, systemd menjalankan profil terpilih setelah jaringan siap. VPN utama memakai endpoint numerik yang disimpan saat aktivasi dan Kill Switch On melindungi jaringan sebelum tunnel yang di-autostart tersedia. Saat Off, jaringan bawaan tersedia sambil menunggu pemulihan. Jika proxy memakai nama endpoint dan DNS host tertahan, proxy bisa memakai alamat terakhir bila sudah pernah disimpan.

VPN Manager memeriksa koneksi aktif secara berkala. Jika link VPN utama hilang, percobaan pertama dimulai saat gangguan terdeteksi. Gangguan koneksi lain menunggu pemeriksaan berikutnya setelah jeda 20 detik. Jeda percobaan berikutnya 40, 80 dan 120 detik, lalu minimal 300 detik berulang setelah percobaan gagal selesai. Gunakan `vpn autostart PROFIL status`, `vpn logs PROFIL` dan `vpn status` untuk melihat progres. Proxy yang dihentikan dengan `vpn proxy stop PROFIL` tetap berhenti saat tunnel disambungkan ulang pada boot yang sama.

`vpn down PROFIL` menghentikan sambung ulang sampai kamu menyambungkan profil lagi atau boot berikutnya. Jika profil juga perlu tetap mati setelah boot, jalankan `vpn autostart PROFIL off` sebelum `vpn down PROFIL`. Untuk VPN utama, Disconnect mengembalikan jaringan bawaan. Pilihan Kill Switch tetap tersimpan untuk gangguan berikutnya.

### Scheduled Reconnect

Jadwal **Off** secara bawaan. Atur di **Schedule** pada menu profil atau gunakan CLI berikut.

```sh
vpn schedule vpn01
vpn schedule vpnmain 6h
vpn schedule vpn01 90m
vpn schedule vpn01 off
```

Pilihan menu adalah 30 menit, 1, 3, 6, 12 dan 24 jam, serta interval khusus. Pada profil tambahan, pilihan umum langsung tersimpan. Untuk VPN utama, konfirmasi interval aktif dengan **Save**. Di **Custom interval** atau CLI, tulis bilangan bulat positif diikuti `m` untuk menit atau `h` untuk jam. Pakai `vpn schedule PROFIL status --json` untuk skrip.

Restart terjadwal dapat memutus sesi aktif. Lihat waktu berikutnya serta IP sebelum dan sesudah saat terverifikasi. IP yang sama tetap berhasil. Jika restart gagal, pemulihan otomatis menangani koneksi dan interval mulai lagi setelah profil sehat.

Interval bertahan setelah reboot. Profil offline menunggu koneksi yang dimulai lewat Connect atau Autostart. Disconnect menjeda jadwal. SOCKS5 yang sebelumnya dihentikan tetap mati selama restart terjadwal.

### Auto Resolve Duplicate IP

**Sebelum upgrade ke v1.3.1** · Auto Resolve menjadi **On** untuk profil tambahan baru dan lama. v1.3.0 menyimpan Off dan belum diatur dengan cara yang sama. Setelah update, atur kembali **Off** pada profil yang boleh berbagi IP. Pilihan Off yang disimpan mulai v1.3.1 bertahan saat update berikutnya. Installer tidak menjalankan atau menghentikan layanan. Monitor profil yang sudah aktif akan memeriksa profil secara otomatis pada giliran berikutnya dan dapat menutup sesi SOCKS5 saat verifikasi.

```bash
vpn auto-resolve-duplicate-ip vpn01 on --apply
vpn auto-resolve-duplicate-ip vpn01 status --json
vpn auto-resolve-duplicate-ip vpn01 off
```

Saat On, listener SOCKS5 ditahan sampai DNS, jalur SOCKS5 privat dan IP publik terverifikasi. Pemeriksaan dimulai saat menyambung, restart, pemulihan, perubahan konfigurasi atau proxy dinyalakan. Periksa **Checking**, **Resolving**, **Blocked** atau **Online** pada status. Saat ditahan, alasan, jumlah percobaan dan perkiraan waktu pemeriksaan berikutnya tersedia. Proxy yang sengaja dihentikan tetap mati.

VPN utama tetap dipertahankan, lalu profil yang tersambung lebih dulu. Jika waktu koneksi tidak lengkap atau seri, nomor profil terkecil didahulukan dan nama menjadi pembeda berikutnya. Profil Off boleh berbagi IP. Jika berbenturan dengan profil Off, profil On yang ditahan. Monitor menutup sesi SOCKS5 yang kalah saat konflik ditemukan. IP bisa berubah di antara pemeriksaan, dan provider bisa terus memberikan IP yang sama.

Tiga percobaan pertama segera dijalankan bila konflik masih terverifikasi. Jeda sejak percobaan selesai berikutnya 30, 60, 120, 180, lalu 300 detik berulang. **Disconnect** atau **Off** membatalkan resolusi profil. [Menu Auto Resolve](GUM.md#auto-resolve-duplicate-ip) · [Aturan F18](PRD.md#f18--auto-resolve-duplicate-ip)

## 9. Pencopotan dan pemulihan tanpa internet

Jika akses SSH dan XRDP sama-sama hilang, masuk lewat konsol provider yang sudah diuji. Untuk perubahan yang belum dikonfirmasi, jalankan `vpn rollback ID` atau `vpn recovery emergency`. Timer 180 detik dan pemulihan saat boot tetap bekerja walau terminal ditutup. Untuk melepas guard yang telah dikonfirmasi, jalankan `vpn recovery release --allow-direct` dari konsol. IP publik asli bisa terlihat kembali.

Pencopotan menolak aturan desktop aktif dan launcher VPN Manager yang masih tersisa. Jalankan `vpn exclude list`, lalu `vpn exclude disable ID_ATURAN` dari sesi desktop pemilik yang membuat launcher agar menu XFCE kembali memakai peluncur aslinya. Setelah jurnal selesai dan guard dilepas, jalankan `vpn uninstall` sebagai pemilik dan ketik `YES` untuk menyetujui. Versi lama menggunakan `bash scripts/uninstall.sh` dari folder proyek. Pencopotan menghentikan profil dan unit VPN Manager. Berkas pemilik, profil, aturan Direct dan pilihan boot tersimpan. Setelah pemasangan ulang, aktifkan lagi pilihan boot dengan `vpn autostart PROFIL on` jika diperlukan. `autostart_armed` di JSON menunjukkan apakah timer boot sudah diaktifkan. Jalankan lagi installer jika pencopotan sebelumnya terhenti setelah berkas program mulai dihapus.

Untuk target VPS, gunakan jalur administrasi Tailscale yang sudah ada dan UFW. Verifikasi [syarat aktivasi](PRD.md#keputusan-terpisah) sebelum perubahan pertama.
