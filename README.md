# VPN Manager

[**Buka panduan pengguna VPN Manager**](https://milyarderpro.github.io/vpnku/)

VPN utama dengan kill switch, beberapa proxy SOCKS5, dan Exclude untuk aplikasi, IP atau subnet di Ubuntu 24.04 XFCE.

## Yang baru di v1.3.2

Status dan navigasi profil tetap bisa dibuka saat monitor memeriksa IP. Permintaan baru masih bisa mendapat `VPN busy` ketika monitor menunggu pembaca lama selesai untuk menangani konflik. [Catatan v1.3.2 dan panduan upgrade](docs/RELEASE_NOTES_V1.3.2.md)

## Riwayat v1.3.1

- **Sebelum upgrade** · Auto Resolve menjadi On pada profil tambahan baru dan lama. v1.3.0 menyimpan Off seperti profil yang belum diatur. Pilih kembali Off setelah update jika profil boleh berbagi IP. Monitor berikutnya dapat menutup sesi SOCKS5. [Panduan migrasi](docs/QUICK_START.md#auto-resolve-duplicate-ip)
- **Konflik IP** · Proxy yang kalah ditahan sampai verifikasi berhasil. Percobaan berlanjut setelah tiga restart dengan jeda bertahap. Perubahan IP di antara pemeriksaan tidak langsung terdeteksi.
- **Menu Gum** · Schedule dan Auto Resolve tampil langsung di profil. Status membuka rincian, Logs membuka log profil. [Contoh navigasi](docs/GUM.md#navigasi-ringkas) · [Catatan v1.3.1](docs/RELEASE_NOTES_V1.3.1.md)

## Riwayat v1.3.0

- **Auto Resolve Duplicate IP** pada v1.3.0 tersedia di **Reconnect** untuk profil tambahan. Saat itu bawaannya Off. Saat aktif, fitur bisa merestart profil hingga tiga kali per konflik sambil mempertahankan VPN utama dan koneksi tertua. [Panduan Auto Resolve](docs/QUICK_START.md#auto-resolve-duplicate-ip)
- **Kill Switch** bawaan Off saat aktivasi pertama VPN utama. Upgrade mempertahankan pilihan On atau Off yang tersimpan. Konfigurasi lama tanpa nilai tetap memakai On. [Catatan v1.3.0](docs/RELEASE_NOTES_V1.3.0.md)

## Perbaikan v1.2.1

Status setelah Disconnect dan waktu tunggu installer diperbaiki. [Catatan rilis](docs/RELEASE_NOTES_V1.2.1.md)

## Yang baru di v1.2.0

- **Disconnect VPN utama** mengembalikan rute dan DNS bawaan. **Connect** memakai lokasi dan key yang masih tersimpan.
- **Kill Switch** bisa diatur On atau Off. Saat VPN putus karena gangguan, On memblokir trafik umum sambil mencoba pulih. Off mengizinkan jaringan bawaan dan IP asli.
- **Scheduled Reconnect** tersedia untuk setiap profil dan bawaan Off. Atur dari menu **Schedule** mulai v1.3.1 atau dengan `vpn schedule PROFIL`. [Catatan v1.2.0](docs/RELEASE_NOTES_V1.2.0.md)

## Instalasi

Gunakan akun pemilik dengan akses sudo, Python 3, curl dan systemd. Jalankan tanpa sudo.

```bash
(set -o pipefail; curl -q -fsSL --proto =https https://milyarderpro.github.io/vpnku/install.sh | bash)
```

Perintah ini mengambil [rilis stabil terbaru](https://github.com/milyarderpro/vpnku/releases/latest) dengan paket `vpn-manager.zip`. [Instalasi dari source](docs/QUICK_START.md#1-pasang-di-ubuntu-2404) juga tersedia.

Installer memeriksa SHA-256 dan kelengkapan paket, memasang dependensi yang kurang melalui APT pada instalasi baru, lalu menjalankan `vpn doctor`. Jika dependensi kurang saat update, proses berhenti sebelum mengubah sistem. VPN utama tetap perlu diaktifkan sendiri. Gunakan perintah ini hanya jika kamu mempercayai situs dan penerbit paket.

## Mulai pakai

Ganti lokasi file dengan konfigurasi WireGuard milikmu. Contoh ini membuat proxy lokal di `socks5://127.0.0.1:1081`.

```bash
vpn import ~/Downloads/vpn01.conf vpn01 --label "New York" --port 1081 &&
vpn up vpn01 &&
vpn status --host-ip
```

| Kebutuhan | Perintah |
|---|---|
| Kelola VPN lewat menu interaktif | `vpn menu` · [Panduan Gum](docs/QUICK_START.md#menu-interaktif) |
| Lihat profil dan proxy | `vpn list` · `vpn proxy list` |
| Sambungkan atau putuskan proxy | `vpn up vpn01` · `vpn down vpn01` |
| Aktifkan otomatis saat boot | `vpn autostart vpn01 on` |
| Lihat jadwal reconnect | `vpn schedule vpn01` |
| Lihat Auto Resolve Duplicate IP | `vpn auto-resolve-duplicate-ip vpn01 status` |
| Lihat aturan Exclude | `vpn exclude list` |
| Perbarui ke rilis stabil | `vpn update` |
| Cek versi aplikasi mulai v1.1.0 | `vpn --version` |
| Copot dan pertahankan profil | `vpn uninstall` |

**VPN utama** menggunakan profil terpisah tanpa port. Siapkan konsol pemulihan sebelum aktivasi. [Ikuti panduan VPN utama](https://milyarderpro.github.io/vpnku/#persiapan) · [Exclude aplikasi](https://milyarderpro.github.io/vpnku/#app) · [Pemulihan](https://milyarderpro.github.io/vpnku/#pulih)

Mulai v1.1.1, Simple Installer dan `vpn update` menyiapkan Gum 0.17+ untuk menu di Ubuntu 24.04 amd64 dan arm64. CLI dan otomasi JSON tetap berjalan tanpa Gum. Jika sudah memakai source yang lebih baru dari rilis stabil, tunggu sampai versi yang sesuai tersedia sebelum menjalankan `vpn update`. [Panduan Gum](docs/QUICK_START.md#menu-interaktif)

Untuk versi lama tanpa `vpn update`, jalankan perintah instalasi dari akun pemilik. [Sebelum uninstall](https://milyarderpro.github.io/vpnku/#uninstall), nonaktifkan aturan aplikasi dan lepas proteksi utama dari konsol. Pencopotan menghentikan proxy dan bisa mengembalikan IP asli.

## Referensi teknis

[Exclude App di XFCE](docs/EXCLUDE_APP.md) menyediakan aturan per aplikasi dari menu dengan profil bawaan. Mode Direct sekali jalan memakai profil sementara.

Ikuti [roadmap pemasangan dan verifikasi VPS](docs/ROADMAP_VPS.md) untuk melanjutkan dari langkah terakhir.

Mulai dari [panduan instalasi dan penggunaan](docs/QUICK_START.md). Baca [catatan uji dan panduan manual 1Browser](docs/TESTING.md) untuk mengetahui hasil teknis dan langkah verifikasi di browser. Temuan dan status verifikasi ulang dicatat di [audit Tahap 1](docs/AUDIT_TAHAP_1.md). Lihat [PRD](docs/PRD.md) untuk keputusan produk, [Issues](https://github.com/milyarderpro/vpnku/issues) untuk pekerjaan aktif, [Milestones](https://github.com/milyarderpro/vpnku/milestones) untuk target rilis dan [arsip implementasi](docs/IMPLEMENTATION_PLAN.md) untuk riwayat.

## Struktur proyek

GitHub Pages menerbitkan folder `docs/` dari branch `main`. Untuk memperbarui panduan interaktif, ubah [docs/index.html](docs/index.html). Perubahan Markdown tidak otomatis mengubah isi panduan interaktif.

```text
vpn-manager/
├── pyproject.toml                  # Paket Python dan perintah vpn
├── src/vpn_manager/
│   ├── cli.py, arguments.py        # Perintah, teks dan JSON
│   ├── menu*.py                    # Menu Gum opsional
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
