# VPN Manager

Satu proyek Python untuk mengelola VPN di Ubuntu PC dan VPS. Target pertama adalah dua profil 1Browser yang memakai dua proxy SOCKS5 lokal secara bersamaan.

**Status** · Fondasi tersedia. Jalankan `vpn doctor` untuk memeriksa Ubuntu.

| Kalau ingin tahu | Baca |
|---|---|
| Fitur, perilaku saat putus dan syarat rilis | [PRD.md](docs/PRD.md) |
| Urutan kerja dan cara menguji setiap tahap | [IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) |
| Lokasi kode dan tanggung jawab setiap bagian | Panduan di bawah ini |

## Struktur proyek

Ini rancangan sampai v1.0. Buat berkas saat fiturnya mulai dikerjakan. PC dan VPS memakai kode yang sama dengan pengaturan terpisah di masing-masing mesin.

```text
vpn-manager/
├── README.md
├── AGENTS.md
├── pyproject.toml                 # Paket, dependensi dan perintah vpn
├── .gitignore                     # Rahasia, lingkungan Python dan hasil uji lokal
├── src/
│   └── vpn_manager/
│       ├── __init__.py
│       ├── cli.py                 # Baca perintah, tampilkan teks atau JSON
│       ├── menu.py                # Menu Gum
│       ├── admin.py               # Periksa pemanggil dan batasi operasi admin
│       ├── config.py              # Baca, validasi dan simpan pengaturan
│       ├── services/              # Aturan dan urutan kerja tiap fitur
│       │   ├── doctor.py          # Pemeriksaan mesin tanpa perubahan
│       │   ├── profiles.py        # Impor, ganti dan hapus profil
│       │   ├── connections.py     # Sambung, putus, sambung ulang dan autostart
│       │   ├── proxy.py           # Pasangan profil dan port SOCKS5
│       │   ├── health.py          # Kesiapan, DNS, IP dan duplikat
│       │   ├── main_vpn.py        # Aktivasi dan penggantian VPN utama
│       │   ├── exclusions.py      # Direct dan peluncur aplikasi
│       │   └── recovery.py        # Perubahan sementara, konfirmasi dan pemulihan
│       └── linux/                 # Cara berinteraksi dengan Ubuntu
│           ├── commands.py        # Jalankan program dengan batas waktu
│           ├── wireguard.py       # Antarmuka dan konfigurasi WireGuard
│           ├── namespace.py       # Ruang jaringan tiap profil
│           ├── socks.py           # Proses proxy dan penghubung lokal
│           ├── routing.py         # Tabel dan aturan rute
│           ├── firewall.py        # Aturan nftables milik VPN Manager
│           ├── dns.py             # Pengaturan DNS per jalur
│           └── systemd.py         # Operasikan layanan dan timer
├── systemd/                       # Berkas unit .service dan .timer untuk dipasang
├── scripts/                       # install.sh dan uninstall.sh
├── tests/
│   ├── unit/                      # Tes logika tanpa akses admin
│   ├── integration/               # Tes jaringan di lingkungan uji terpisah
│   └── fixtures/                  # Data tiruan untuk pengujian
└── docs/                          # Rencana, panduan pakai, uji manual dan pemulihan
    ├── PRD.md
    └── IMPLEMENTATION_PLAN.md
```

Tambahkan `__init__.py` di setiap subpaket Python. Nama paket memakai garis bawah karena diimpor oleh Python. Nama proyek tetap `vpn-manager` dan perintah pengguna cukup `vpn`.

## Cara kode bekerja

Misalnya pengguna memilih **Sambungkan vpn01** lewat Gum atau mengetik `vpn up vpn01`.

1. `menu.py` atau `cli.py` membaca pilihan pengguna. Keduanya meminta operasi yang sama.
2. Untuk perubahan berizin tinggi, komponen admin memeriksa identitas pemanggil, tindakan dan profil yang boleh diakses. Pemeriksaan wajib dilakukan di sisi yang memegang izin admin. Pisah berkas saja tidak memberi perlindungan.
3. `services/connections.py` mengatur urutan sambung dan pembersihan jika gagal. Modul ini memakai fungsi di `linux/` untuk mengatur jaringan dan layanan.
4. `services/health.py` memeriksa hasilnya. Menu dan CLI menampilkan hasil yang sama dalam bentuk yang sesuai. Agen memakai CLI dengan `--json`.

## Aturan agar mudah dirawat

- Simpan keputusan tentang perilaku fitur di `services/`. Modul `linux/` menangani tindakan sistem tanpa mengimpor menu atau layanan fitur. Contohnya, keputusan kapan memblokir akses ada di layanan, sedangkan cara memasang aturan ada di `linux/firewall.py`.
- Jalankan program sistem lewat `linux/commands.py`. Jangan menerima perintah shell bebas dari menu, agen atau berkas impor. Aplikasi pengguna tetap berjalan dengan izin pengguna biasa.
- Gunakan Bash untuk memasang dan mencopot aplikasi. Unit systemd memanggil kode Python yang sama. Hindari menyalin aturan VPN ke skrip atau unit.
- Beri nama tes sesuai perilaku yang diuji, misalnya `tests/unit/test_profiles.py` untuk impor dan `tests/integration/test_proxy_isolation.py` untuk isolasi dua proxy. Tes biasa tidak boleh mengubah jaringan mesin.
- Tambahkan modul baru ketika punya tugas yang jelas. Hindari berkas penampung seperti `utils.py` untuk fungsi yang tidak saling terkait. Jika struktur berubah, perbarui panduan ini bersama perubahan kode.

## Data mesin tetap di luar proyek

| Lokasi di mesin | Isi |
|---|---|
| `/etc/vpn-manager/` | Pengaturan permanen, port dan aturan |
| `/etc/vpn-manager/profiles/` | Konfigurasi WireGuard dan kunci khusus root |
| `/run/vpn-manager/` | Status sementara dan kunci untuk mencegah perubahan bersamaan |
| `/var/lib/vpn-manager/` | Data pemulihan dan IP acuan yang harus bertahan setelah reboot |

Jangan menaruh konfigurasi VPN asli, kunci pribadi, log mentah atau salinan kondisi jaringan di repositori. Siapkan aturan pengabaian Git sebelum pengujian dengan data nyata.

## Mulai dari tahap 1A

Buat `pyproject.toml`, `.gitignore`, paket Python, `cli.py`, `config.py`, `services/doctor.py`, `linux/commands.py`, `scripts/install.sh` dan tes awal. Hasil pertama adalah `vpn doctor` yang bisa memeriksa mesin tanpa mengubah jaringan. Modul proxy, VPN utama, menu dan pemulihan menyusul sesuai tahap masing-masing.
