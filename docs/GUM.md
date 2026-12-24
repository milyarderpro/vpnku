# Menu Gum untuk VPN Manager

**Usulan setelah rilis · F13–F14** · Belum diimplementasikan. Ketik `vpn menu` dari SSH atau terminal XFCE sebagai pemilik. Pengguna bisa melihat keadaan VPN, memilih profil dan menjalankan tindakan tanpa menghafal perintah.

Acuan awal ada di [PRD F13](https://github.com/milyarderpro/vpnku/blob/b799a428781fe3ba7e60d19ffd9099e238098659/docs/PRD.md#L57-L58) dan [plan 3C](https://github.com/milyarderpro/vpnku/blob/b799a428781fe3ba7e60d19ffd9099e238098659/docs/IMPLEMENTATION_PLAN.md#L153-L160). Pertahankan [PRD saat ini](PRD.md), [izin CLI](../src/vpn_manager/admin.py) dan [batas Exclude App](EXCLUDE_APP.md). Menu tetap opsional.

## Beranda

Contoh layar 80 kolom dengan data ilustrasi. Baris profil dapat dipilih langsung. Tidak ada menu Profiles tambahan.

```text
 VPN MANAGER                                      Checked 14:32
 Main  vpnmain  US NYC     Verified          Protection  Active
 ──────────────────────────────────────────────────────────────
   PROFILE      LOCATION    STATUS     PUBLIC IP         SOCKS5
 › vpn01        US LTM      Online     192.0.2.15        1081
   vpn02        US DTW      Online     198.51.100.7      1082
   vpnmain      US NYC      Online     203.0.113.21      Main

   + Import profile
   Private keys
   Exclude apps & IPs
   Diagnostics
   Refresh
   Exit

 ↑↓ Move     Enter Select     Esc Back
```

- Gunakan teks Inggris singkat. Pilihan aktif berwarna sian dengan penanda `›`. Hijau untuk hasil terverifikasi, kuning untuk peringatan, merah untuk kegagalan. Tetap jelas dengan `--no-color`.
- Gunakan satu hasil status per pembaruan. Tampilkan waktu pengukuran sebenarnya. IP tabel adalah IP profil. Periksa IP host hanya saat pengguna memilihnya. Jangan meminta IP host atau memindai semua aplikasi setiap kembali ke beranda.
- Pisahkan koneksi utama dari perlindungan. Bila tunnel mati dan perlindungan aktif, tampilkan `Main offline · Protection active · Internet blocked`. Jika proteksi belum terbukti, tampilkan `Protection unverified`. Jangan menyimpulkan kondisi dari warna atau status layanan saja.
- Jika kosong, sorot Import. Jika daftar panjang, sediakan pencarian. Di bawah 70 kolom tampilkan nama, status dan port. Pindahkan detail lain ke layar profil. Setelah tindakan, kembali ke pilihan terakhir. Esc di beranda keluar tanpa mematikan layanan.

## Pilih profil

```text
 vpn01  /  US LTM                                     Online
 IP     192.0.2.15      DNS  OK       Autostart  On
 SOCKS5 socks5://127.0.0.1:1081

 › Reconnect
   Disconnect
   Autostart
   Proxy settings
   Edit profile
   Recent logs
   Back
```

- Profil offline menawarkan Connect. Profil online menawarkan Reconnect dan Disconnect. Setelah berhasil, tampilkan satu baris hasil dan perbarui status. Pisahkan putus sekarang dari pilihan autostart untuk boot berikutnya.
- Tampilkan URL proxy lengkap pada baris tersendiri agar mudah disalin lewat terminal SSH. Pengaturan proxy menawarkan tambah port atau mulai dan hentikan layanan sesuai keadaan.
- Edit profile berisi Rename label, Replace config dan Delete jika diizinkan. Jelaskan dampak sebelum mengubah atau menghapus. Tampilkan nama profil dan jadikan Cancel pilihan awal. Untuk VPN utama sembunyikan tindakan yang tidak didukung. Peringatkan dampak putus dan reconnect terhadap internet.
- VPN utama yang belum aktif dapat dipratinjau lewat `main --dry-run`. Biarkan aktivasi pertama, konfirmasi transaksi dan pemulihan darurat mengikuti [panduan CLI](QUICK_START.md). Menu awal tidak membuat alur pemulihan kedua.

## Dua alur yang sering dipakai

**Import profile** · Buka pemilih berkas di `~/VPN-Manager/configs/` milik pengguna. Gunakan lokasi awal yang sama untuk Replace config. Buat folder saat pertama kali diperlukan dengan izin `0700` sebagai pengguna biasa. Jangan mengubah izin folder yang sudah ada.

```text
 Select configuration
 ~/VPN-Manager/configs/

 › sg-sng.conf
   us-ltm.conf
   Browse other folders
   Back
```

Tampilkan subfolder dan berkas `.conf`. Pengguna bisa naik ke folder induk, menjelajahi folder lain atau mengetik lokasi berkas yang bisa dibaca, termasuk di Downloads. Jika folder awal kosong atau gagal dibuka, tetap sediakan pilihan tersebut. Pada impor berikutnya mulai lagi dari folder khusus.

Folder ini untuk koleksi berkas sumber pengguna. Biarkan berkas di lokasi asal tanpa memindahkan atau menggandakannya otomatis ke koleksi. Setelah Save berhasil, profil menyimpan konfigurasi dan kunci yang diperlukan secara internal sehingga tetap berfungsi jika berkas asal dipindah atau dihapus.

CLI dan Gum mengikuti keputusan yang sama sebelum menyimpan profil.

| Isi PrivateKey di bagian Interface | Tindakan |
|---|---|
| Kunci valid | Otomatis gunakan kunci dari berkas. Lewati pemilihan dan input kunci. Jika sudah tersimpan, pakai referensi yang sama. Jika baru, sarankan nama unik otomatis dan simpan bersama profil saat pengguna memilih Save. |
| Baris tidak ada, nilai kosong atau tepat `<insert_your_private_key_here>` | Tawarkan kunci tersimpan atau Add private key. Jika daftar kosong, langsung tawarkan penambahan. CLI tanpa dialog meminta sumber kunci melalui pesan kesalahan bila belum diberikan. |
| Nilai lain yang rusak atau beberapa baris PrivateKey | Tolak dengan alasan singkat tanpa menampilkan nilai kunci. Jangan diam-diam menggantinya dengan kunci lain. |

Jangan mengubah berkas sumber. Jika pilihan CLI bertentangan dengan kunci valid dalam berkas, tolak konflik. Jangan mencetak nilai kunci di layar, log atau JSON. Saat batal, jangan membuat profil atau menyimpan kunci baru dari impor. Validasi koneksi bersamaan terpisah dari penyimpanan profil.

Sarankan nomor profil berikutnya, label dari nama berkas dan port SOCKS5 yang tersedia. Port kosong berarti tanpa proxy. Autostart awal Off. Save hanya menyimpan. Save & Connect meminta koneksi profil biasa secara eksplisit. Aktivasi VPN utama tetap terpisah.

```text
 Import profile
 File      sg-sng.conf
 Key       From file
 Profile   vpn03          Label  Singapore
 SOCKS5    127.0.0.1:1083

 › Save       Save & Connect       Edit       Cancel
```

**Private keys** · Setelah CLI mendukung penyimpanan terpusat, tampilkan nama, ID publik pendek, jumlah profil dan jumlah koneksi aktif. Izinkan tambah dengan input tersembunyi, lihat profil pengguna kunci, ubah nama dan hapus hanya jika tidak dirujuk profil mana pun, termasuk profil offline.

**Exclude apps & IPs** · Tampilkan aturan tersimpan. Pilih Add app untuk mencari aplikasi berdasarkan nama. Tampilkan ID jika nama sama dan alasan singkat bila tidak didukung. Pilih Add IP atau Add subnet untuk tujuan jaringan. Aturan lama tetap bisa dikelola.

```text
 EXCLUDE                                      Uses your real IP
 ID   TYPE     TARGET                                RULE
 03   App      Google Chrome                         Enabled
 04   IP       192.0.2.44                            Disabled

 › Add app      Add IP      Add subnet      Manage rule      Back
```

Enabled menunjukkan aturan tersimpan. Sesi aktif hanya boleh ditampilkan jika terbukti. Setelah menambah aplikasi, beri petunjuk menutup proses lama dan membukanya dari menu XFCE. Sebelum pencabutan, ingatkan pengguna untuk menyimpan pekerjaan. Bila CLI mengembalikan ID transaksi, langsung tampilkan ID, waktu yang tersedia dan perintah konfirmasi serta rollback dari hasil CLI. Jangan menunda tampilan ini dengan pemeriksaan lain, mengonfirmasi otomatis atau mengartikan Esc sebagai rollback.

## Implementasi hemat

1. **Menu dasar.** Tambahkan `vpn menu` dan satu modul tampilan Python. Gunakan [Gum](https://github.com/charmbracelet/gum) untuk pilihan, pencarian, input dan konfirmasi. Gunakan tampilan terminal yang ada untuk ringkasan. Fokus pada beranda, tindakan profil, proxy, autostart, log dan Diagnostics. Diagnostics menawarkan Doctor, Check host IP dan Check duplicates.
2. **Pengelolaan.** Tambahkan import, edit dan Exclude menggunakan mekanisme pilihan yang sama. Satu branch dan satu PR. Tetap gunakan checklist proyek saat implementasi dimulai.

| Tampilan | Operasi CLI yang dipakai |
|---|---|
| Beranda dan detail | `status`, `info`, `autostart ... status` |
| Connect, Disconnect, Reconnect | `up`, `down`, `restart` |
| Rename label, Replace config, Delete | `label`, `replace`, `delete` |
| Proxy dan log | `proxy list/add/start/stop`, `logs` |
| Import dan pengecualian | `import`, `exclude apps/list/add/enable/disable/remove` |
| Diagnostics | `doctor`, `status --host-ip`, `check --duplicates` |

Pakai jalur eksekusi CLI yang sama dan data terstruktur. Jangan membaca ulang tabel sebagai teks. Kirim ID asli melalui daftar argumen tanpa shell. Gum berjalan sebagai pengguna, seluruh pemeriksaan admin dan kunci transaksi tetap berlaku. Jika sibuk, tawarkan Refresh. Jangan mengulang tindakan perubahan secara otomatis. Jika perintah gagal, tampilkan alasan dan satu tindakan yang relevan.

`vpn` tanpa argumen tetap seperti versi rilis. Perintah biasa dan JSON v1 tetap bekerja tanpa Gum. Jika Gum tidak tersedia atau tidak ada terminal interaktif, beri petunjuk CLI dan keluar tanpa dialog atau instalasi otomatis. Tidak ada daemon baru, polling, database atau perubahan instalasi VPS untuk menu.

**Selesai bila** pengguna bisa memilih profil, melihat alamat proxy, mengelola aturan dan membatalkan dengan aman. Uji navigasi dengan data tiruan, termasuk daftar kosong, terminal sempit, izin ditolak, status sibuk, tidak ada Gum dan JSON tanpa dialog. Pastikan aksi memakai ID yang benar ketika urutan daftar berubah. Gunakan bukti jaringan yang masih berlaku. Jangan mengulang pengujian boot hanya untuk perubahan tampilan.
