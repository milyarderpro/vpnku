# VPN Manager

[**Buka panduan pengguna VPN Manager**](https://milyarderpro.github.io/vpnku/)

VPN Manager mengelola profil WireGuard terpisah di VPS Ubuntu 24.04 dengan XFCE. Tiap profil bisa punya alamat SOCKS5 di `127.0.0.1` dengan port yang bisa dipilih. Aplikasi juga menyediakan VPN utama dengan kill switch dan perlindungan DNS, autostart per profil, sambung ulang terbatas, dan pengecualian Direct untuk aplikasi, IP, dan subnet. Ikuti syarat verifikasi VPS sebelum aktivasi produksi.

[Exclude App di XFCE](docs/EXCLUDE_APP.md) menyediakan aturan per aplikasi dari menu dengan profil bawaan. Mode Direct sekali jalan memakai profil sementara.

Ikuti [roadmap pemasangan dan verifikasi VPS](docs/ROADMAP_VPS.md) untuk melanjutkan dari langkah terakhir.

Mulai dari [panduan instalasi dan penggunaan](docs/QUICK_START.md). Baca [catatan uji dan panduan manual 1Browser](docs/TESTING.md) untuk mengetahui hasil teknis dan langkah verifikasi di browser. Temuan dan status verifikasi ulang dicatat di [audit Tahap 1](docs/AUDIT_TAHAP_1.md). Kebutuhan produk serta urutan pengerjaan ada di [PRD](docs/PRD.md) dan [rencana implementasi](docs/IMPLEMENTATION_PLAN.md).

## Struktur proyek

GitHub Pages menerbitkan folder `docs/` dari branch `main`. Untuk memperbarui panduan interaktif, ubah [docs/index.html](docs/index.html). Perubahan Markdown tidak otomatis mengubah isi panduan interaktif.

```text
vpn-manager/
├── pyproject.toml                  # Paket Python dan perintah vpn
├── src/vpn_manager/
│   ├── cli.py, arguments.py        # Perintah, teks dan JSON
│   ├── output.py, messages.py      # Tampilan Rich dan pesan terminal
│   ├── admin.py, worker.py         # Operasi admin dan proses layanan
│   ├── config.py, wg_config.py     # Penyimpanan dan validasi WireGuard
│   ├── services/                   # Profil, koneksi, proxy, VPN utama dan pemulihan
│   └── linux/                      # Eksekusi perintah, namespace, WireGuard,
│                                   # systemd, relay dan pemeriksaan jaringan
├── scripts/                        # Installer, uninstaller dan titik masuk Python
├── systemd/                        # Unit tunnel, SOCKS5, autostart dan pemulihan
├── tests/
│   ├── unit/                       # Tes tanpa root dan internet
│   ├── integration/                # Uji namespace kernel dan installer terisolasi
│   └── vm/                         # Uji boot dan pemulihan di VM Ubuntu sementara
└── docs/                           # PRD, rencana, panduan pakai dan catatan uji
```

CLI membaca berkas impor dengan izin akun pemanggil. Komponen admin memvalidasi identitas dan perintah sebelum menyimpan konfigurasi atau mengubah layanan. systemd mengelola tiap profil secara terpisah. WireGuard membawa paket aplikasi dari namespace profil, sedangkan socket transport WireGuard menggunakan jalur bawaan host. Pendengar SOCKS5 di localhost menyambung ke microsocks melalui socket Unix milik akun layanan. Profil dapat memakai alamat internal tunnel yang sama karena tabel rutenya terpisah.

Gunakan mesin dengan satu pemilik tepercaya. Aplikasi lokal yang bisa mengakses loopback dapat memakai proxy pada mesin tersebut.

| Lokasi di mesin | Isi |
|---|---|
| `/etc/vpn-manager/` | Pengaturan pemilik dan profil. Berkas pribadi memakai mode `0600`. |
| `/etc/netns/` | Tautan resolver untuk profil yang aktif. |
| `/run/vpn-manager/` | Status, resolver sementara dan kunci perubahan. |
| `/run/vpn-manager-relays/` | Socket Unix proxy. |
| `/var/lib/vpn-manager/` | Jurnal pemulihan, status VPN utama, aturan Direct, dan alamat endpoint terakhir. |

Simpan konfigurasi asli dan bukti uji pribadi di luar repositori. Lihat pembagian tanggung jawab modul dan aturan perubahan jaringan di [AGENTS.md](AGENTS.md).
