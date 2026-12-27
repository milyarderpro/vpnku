# VPN Manager · Rencana implementasi

**Target rilis** · VPS Ubuntu 24.04 dengan XFCE. PC lokal hanya untuk pengembangan. Lab Ubuntu Server sudah menguji boot, pemulihan, SSH LAN dan Docker dengan gateway privat. Gunakan kembali bukti itu sejauh sesuai dengan [kebutuhan VPS](PRD.md).

## Pemeliharaan setelah v1.2.1

- [ ] Terapkan Kill Switch Off untuk aktivasi pertama VPN utama. Periksa pratinjau CLI dan Gum, penggunaan IP asli saat gangguan serta isolasi SOCKS5. Uji upgrade dengan pilihan On, Off dan konfigurasi lama tanpa nilai agar perilaku sebelumnya tetap berlaku.

### Auto Resolve Duplicate IP

- [ ] Implementasikan [F18](PRD.md#f18--auto-resolve-duplicate-ip) melalui CLI, JSON v1 dan [Gum](GUM.md#auto-resolve-duplicate-ip--rencana). Pakai pemeriksaan F11 dan timer yang ada. Pisahkan urutan koneksi dari waktu perbaikan proxy. Jangan mengubah jalur trafik.
- [ ] Simulasikan dua dan tiga profil berbagi IP, waktu sama, VPN utama, Off, Disconnect, data belum terverifikasi, jadwal bersamaan dan kegagalan yang dipulihkan 9A. Buktikan berhasil sebelum batas dan berhenti setelah tiga percobaan tanpa loop.
- [ ] Lab CI terisolasi membuktikan sesi profil lama dan profil lain tetap berjalan, hanya target restart, serta SOCKS5 tidak memakai IP host saat gagal. Tidak perlu akun penyedia atau 1Browser.

## Kandidat v1.2.1

- [x] Reproduksi laporan Blocked dan kegagalan lock di `6f25ac3`. Uji empat status CLI, JSON v1, kode keluar dan tabel Gum.
- [x] Uji flock bebas, dilepas saat menunggu, timeout dipercepat dan recovery pending. 333 tes unit lulus. Ruff lint dan format, sintaks Bash dan diff bersih.
- [x] Pakai bukti jaringan dan boot [9C](TESTING.md#tahap-9c--scheduled-reconnect) karena logika jaringan dan boot tetap sama.
- [x] Verifikasi ZIP dan SHA-256, instalasi baru dan upgrade resmi v1.2.0 dengan konfigurasi serta jadwal tersimpan di [CI pada 0d2b987](https://github.com/milyarderpro/vpnku/actions/runs/51983727044).
- [x] Review Technical Lead lulus pada `0d2b987`.
- [x] PR #34 masuk main. Tag v1.2.1 menunjuk ke `920b720`. Rilis Latest, unduhan publik, checksum dan installer Pages terverifikasi.
- [x] Pemilik mengonfirmasi v1.2.1 di VPS. IP host cocok dengan VPN utama. Sembilan dari 14 profil online, DNS OK dan IP unik.

## Tahap 9 · v1.2.0

Satu branch aktif `codex/main-vpn-controls` dari `e3a14a8`, satu [PR #31](https://github.com/milyarderpro/vpnku/pull/31), satu rilis stabil dan satu pembaruan VPS. Rencana [#32](https://github.com/milyarderpro/vpnku/pull/32) masuk 9A. Pertahankan instalasi awal, penyedia VPN, protokol dan isolasi proxy.

**Urutan** · 9A → review → 9B → review → 9C → review akhir. Lanjutkan di PR yang sama setelah tiap review. Catat SHA dan bukti tiap bagian di handover. Tidak perlu merge atau memasang versi antara. [PRD](PRD.md#f12--reconnect-v120) · [Menu](GUM.md#reconnect-v120) · [Insiden](../HANDOVER.md#insiden-reconnect) · [VPS](ROADMAP_VPS.md#rilis-v120)

### 9A · Auto Reconnect dan stabilitas

- [x] Di `tests/unit/test_automatic.py`, buktikan dengan jam simulasi bahwa setelah empat kegagalan v1.1.1 tetap memantau tanpa mencoba lagi. Reproduksi terpisah untuk stop timeout dan unit Failed. Jangan menyimpulkan penyebab insiden dari jam log tanpa tanggal.
- [x] Di `services/automatic.py`, gunakan timer systemd per profil yang ada. Percobaan 1–4 menunggu 20, 40, 80, 120 detik. Percobaan ke-5 dan berikutnya menunggu 300 detik per percobaan selama gangguan sementara. Tidak ada proses baru, sleep panjang atau kunci transaksi yang ditahan selama menunggu. Hormati jadwal awal boot dan VPN utama sesuai PRD.
- [x] Pulihkan juga profil yang sudah berstatus `exhausted` sebelum upgrade jika masih diminta aktif. Hindari percobaan serentak berulang saat banyak profil gagal. Saat sehat, kosongkan hitungan dan jadwal. Periksa ulang permintaan, peran, key dan transaksi sebelum menulis. Operasi sibuk tidak menghabiskan percobaan. `vpn down` menang atas jadwal lama, termasuk saat waktunya bersamaan.

**Pulihkan hanya bagian yang gagal**

- [x] Bedakan masalah tunnel, jalur terlindungi, DNS dan SOCKS5. Konfirmasi ulang gangguan sebelum memutus koneksi. Jika tunnel sehat dan proxy diminta, perbaiki proxy saja. Hormati `vpn proxy stop`. Tangani unit Failed tanpa mengabaikan timeout atau menyalakan proses kedua sebelum proses lama dipastikan berhenti. Jangan reset layanan seluruh mesin.
- [x] Untuk kegagalan tunnel profil tambahan, gunakan ulang `services/connections.py` dan `linux/wireguard.py`. Saat mencoba kembali, baca DNS endpoint melalui jalur yang diizinkan. Prioritaskan alamat valid lain jika alamat sebelumnya gagal, satu alamat per percobaan. Jangan selalu memilih alamat pertama saat urutan DNS berubah. Jika DNS gagal, gunakan cache yang sesuai konfigurasi saja. Untuk IP tetap atau satu alamat, coba lagi sesuai jeda. Jangan mengubah file sumber, pindah negara atau mengganti key.
- [x] VPN utama memakai jalur reconnect yang ada dengan endpoint tersimpan. Pertahankan guard, SSH, Tailscale, Exclude dan Public Access. Jangan mulai transaksi aktivasi baru. Jangan ganggu profil lain atau menyambungkan dua profil dengan key yang sama.
- [x] Pastikan tunnel, DNS dan proxy yang diminta sudah sehat sebelum menyatakan pulih. Verifikasi IP sesuai F11 setelah penyambungan, tanpa menambah pemeriksaan IP publik setiap putaran atau memutus tunnel sehat hanya karena layanan cek IP gagal. Tampilkan alasan dan waktu coba berikutnya di status reconnect serta log singkat bertanggal untuk kegagalan. Jaga JSON v1, kode keluar dan kerahasiaan key.

**Bukti 9A** · [Catatan pengujian](TESTING.md#tahap-9a--auto-reconnect-dan-stabilitas)

- [x] Unit dengan waktu simulasi. Buktikan pulih setelah lebih dari empat kegagalan, jeda 300 detik berulang, penghentian manual, konflik key, layanan gagal berhenti, pergantian alamat DNS, IP tetap serta IP publik yang tidak berubah. Uji beberapa profil gagal bersamaan dengan satu profil sehat.
- [x] GitHub Actions Ubuntu terisolasi membuktikan proxy pulih tanpa restart tunnel sehat, alamat kedua berhasil saat alamat pertama gagal, dan profil sebelah tetap mengirim trafik. VPN utama pulih dengan endpoint tersimpan dan guard tetap aktif. Trafik profil yang gagal tidak keluar lewat IP host. [CI 9A](https://github.com/milyarderpro/vpnku/actions/runs/51901689105)
- [x] Review 9A pada `4386281`. Disconnect menghentikan retry dan pemulihan proxy mempertahankan tunnel sehat. Lanjut 9B di PR yang sama.
- [x] Koreksi jeda 9A. Simulasi percobaan yang dimulai di detik 100 dan gagal di detik 145 menjadwalkan percobaan berikutnya di detik 445.

### 9B · VPN utama

- [x] **1. Tetapkan keadaan dan tes regresi.** Bedakan profil utama tersimpan, keinginan tersambung, pilihan Kill Switch dan perlindungan aktual. Uji dulu kasus v1.1.1 yang masih memblokir setelah Disconnect. Migrasi mempertahankan sesi, aturan, autostart dan blokir lama sampai ada tindakan eksplisit. Jangan simpan salinan key baru.
- [x] **2. Pulihkan internet biasa.** Di `services/main_vpn.py` dan `automatic.py`, bedakan permintaan manual dari putus mendadak. Disconnect menghentikan reconnect, mengembalikan rute, DNS, IPv6 serta jalur Docker semula dan mempertahankan identitas utama. Jangan memanggil `recovery release` apa adanya karena menghapus status utama dan dapat menutup sesi Direct. Pastikan aplikasi yang dikecualikan tetap bisa dibuka saat offline. Connect memasang kembali aturan tersimpan dan memeriksa tunnel, DNS dan IP host. Ulangi Connect atau Disconnect tanpa efek ganda.
- [x] **3. Tangani gangguan.** On memblokir trafik umum selama putus, Off memulihkan jaringan bawaan. Gunakan pemulihan 9A selama koneksi masih diminta. Jika Off dan VPN putus, jelaskan penggunaan IP asli sebelum pilihan diterapkan. Uji autostart On/Off, reboot setelah putus manual dan gangguan di VM. Jika pemulihan tidak lengkap, tampilkan status belum terverifikasi. Jangan mengumumkan sukses palsu.
- [x] **4. Hubungkan CLI dan Gum.** Gunakan `vpn up/down/restart PROFIL` dan kontrol Kill Switch On/Off yang sama di kedua antarmuka. Bedakan Offline dengan internet biasa dari Offline terblokir. Jaga JSON v1, validasi admin, satu operasi tulis dan fokus aman. Pertahankan pemulihan independen untuk perubahan berisiko. Menu menangani ID sendiri.
- [x] **5. Bukti kontrol utama.** Di lab bandingkan jalur keluar host dan Docker saat awal, Connect, Disconnect, gangguan On/Off dan Connect ulang. Pastikan dua SOCKS5 tetap di jalur masing-masing dan tidak bocor saat salah satunya mati. Periksa Direct, akses admin lama dan baru, Public Access serta aturan pihak lain. Gunakan kembali hasil ini saat menguji pergantian lokasi bila jalurnya tidak berubah.

**Change location dan Change private key**

- [x] **6. Gunakan pemilih dan validasi yang ada.** Perluas `change-location` dan `change-key` ke profil utama di admin serta Gum. Gunakan aturan key F17, pratinjau dan token yang sudah ada. Saat offline simpan tanpa menyambungkan. Saat online tolak konflik key aktif, perubahan lintas sesi, tujuan tidak valid dan konflik Exclude sebelum memutus tunnel lama.
- [x] **7. Ganti server secara aman.** Verifikasi DNS lokasi dan rute fisik ke alamat endpoint baru tanpa membuka trafik umum. Perbarui konfigurasi, endpoint tersimpan, key dan aturan terkait bersama-sama. Restart dan pergantian terencana tidak boleh dianggap Disconnect. Periksa IP host sesuai tunnel, DNS, jalur admin dan perlindungan. Jika gagal atau transaksi terputus, gunakan pemulihan independen untuk mengembalikan konfigurasi serta kebijakan lama. Jika server lama tidak tersedia, ikuti pilihan Kill Switch dan laporkan kondisi sebenarnya.
- [x] **8. Bukti 9B.** Uji ganti lokasi dan key saat offline dan online, key dari file atau tersimpan, konflik, endpoint hostname, kegagalan dan rollback. Pastikan Connect berikutnya memakai server terakhir yang berhasil. Dua proxy lain tetap aktif dengan port dan key yang sama. Tidak perlu menguji tiap negara.

[Bukti dan batas pengujian 9B](TESTING.md#tahap-9b--kendali-vpn-utama)

- [x] R1 review `97b9e3f` · Autostart menyimpan permintaan boot sebelum pemeriksaan key. Regresi membuktikan retry saat key bebas dengan Kill Switch On dan Off, Disconnect baru tetap menang, Autostart Off tetap offline, dan permintaan proxy profil tetangga tetap aktif. [Catatan R1](../HANDOVER.md#mulai-di-sini--rencana-v120)
- [x] Review 9B lulus pada `43ac1e8`. Disconnect manual mengembalikan internet biasa, gangguan mengikuti Kill Switch dan dua proxy tetap mandiri. R1 ditutup. Lanjut 9C.

### 9C · Scheduled Reconnect

- [x] Tambahkan jadwal per profil utama maupun tambahan melalui CLI dan Gum. Simpan Off sebagai bawaan. Pilihan 30 menit, 1, 3, 6, 12, 24 jam atau durasi khusus positif dalam menit atau jam. Simpan interval setelah reboot tanpa mengubah autostart.
- [x] Pakai timer per profil dan jalur Restart yang sudah ada. Hitung dari koneksi terakhir yang berhasil. Jangan mengejar jadwal terlewat atau memulai dua aksi bersamaan. Jika interval diubah ketika tenggat sudah lewat, mulai interval baru dari waktu simpan. Saat offline, tunggu Connect. Disconnect menghentikan jadwal sampai tersambung lagi. Hormati proxy yang dimatikan manual.
- [x] Tunda saat transaksi aktif, profil sibuk atau sedang dipulihkan. Kegagalan terjadwal masuk pemulihan 9A, tanpa pengulangan ganda. VPN utama memakai perlindungan pergantian 9B. Tampilkan interval, waktu berikutnya dan IP terverifikasi sebelum serta sesudah bila tersedia. IP sama tetap sah.
- [x] Uji dengan jam simulasi dan Gum/PTY. Cakup Off, interval khusus dan tidak valid, perubahan interval, Disconnect, reboot, dua jadwal bersamaan, IP sama atau berubah, percobaan gagal lalu pulih dan profil tetangga yang tetap sehat. [Bukti pengujian 9C](TESTING.md#tahap-9c--scheduled-reconnect)
- [x] Review 9C lulus pada `192c529`. CI kernel, VM Ubuntu dan Ruff terverifikasi. `079d692` hanya menambahkan dokumentasi. Lanjut penutupan Tahap 9.

### Penutupan Tahap 9

- [x] Naikkan versi CLI, Gum dan metadata ke v1.2.0. Selaraskan README, Quick Start, GitHub Pages dan [catatan v1.2.0](RELEASE_NOTES_V1.2.0.md).
- [x] Jalankan suite unit akhir, Gum/PTY, Ruff lint dan format serta pemeriksaan diff. Gunakan kembali bukti kernel dan boot Tahap 9. [Bukti pengujian](TESTING.md#kandidat-rilis-v120)
- [x] Bentuk satu ZIP dan SHA-256. Buktikan pemasangan baru dan upgrade resmi v1.1.1 dari ZIP yang sama pada Ubuntu terisolasi. Verifikasi konfigurasi lama dan Scheduled Reconnect bawaan Off.
- [x] Review akhir Technical Lead lulus. Digest ZIP `2e5832a` cocok dan instalasi baru serta upgrade lulus. [Bukti kandidat](TESTING.md#kandidat-rilis-v120)
- [x] Pemilik menyetujui merge PR #31 ke main.
- [x] [v1.2.0](https://github.com/milyarderpro/vpnku/releases/tag/v1.2.0) terbit sebagai Latest di `a602d96`. Installer Pages, ZIP dan checksum terverifikasi tanpa login.
- [x] Pemilik mengonfirmasi pemasangan v1.2.0 di VPS. Jaringan bawaan aktif, 6/10 profil online, DNS OK dan IP unik.
- [x] VPS beralih dari IP biasa ke IP VPN utama terverifikasi. Enam profil tambahan tetap online dengan IP yang sama.
- [x] Disconnect mengembalikan IP asli di VPS. Enam profil tambahan tetap online dengan IP sama.
- [x] Perbaiki pelaporan jaringan bawaan setelah Disconnect. Tampilkan Host Default network dan vpnmain Offline tanpa peringatan blokir palsu. Uji CLI dan JSON, cek Gum serta bedakan gangguan yang benar-benar terblokir.
- [x] Pemilik mengonfirmasi VPN utama tersambung dengan IP Indonesia setelah pindah ke id-jak.
- [x] Pemilik mengonfirmasi login SSH publik baru berhasil saat VPN utama aktif di VPS v1.2.0.
- [x] Pemilik mengonfirmasi Scheduled Reconnect berhasil lewat `vpn menu` di VPS.

## v1.1.1 · Gum pada instalasi dan pembaruan

[F13–F14](PRD.md#f13f14--menu-gum-opsional) · [Panduan](QUICK_START.md#menu-interaktif) · [Bukti pengujian](TESTING.md#gum-pada-instalasi-dan-pembaruan-v111)

- [x] Installer dalam ZIP memakai Gum 0.17+ yang kompatibel atau memasang salinan privat dengan SHA-256 terpatok untuk amd64 dan arm64. Manifest mencatat salinan yang dikelola agar bisa dicopot.
- [x] Menu dan doctor memakai pemeriksaan versi yang sama sebagai pengguna biasa dengan batas waktu. CLI dan JSON v1 tetap tersedia tanpa Gum.
- [x] Ubuntu 24.04 terisolasi membuktikan instalasi bersih, update dari paket publik v1.1.0 tanpa Gum, Gum kompatibel dan usang, penolakan unduhan gagal atau rusak, pemasangan ulang, uninstall dan menu pemilik lewat PTY. [GitHub Actions](https://github.com/milyarderpro/vpnku/actions/runs/51773441061)
- [x] Technical Lead menyetujui R1 di `a8f7ed5`. [v1.1.1](https://github.com/milyarderpro/vpnku/releases/tag/v1.1.1) terbit dari `1dc28c4` dengan izin pemilik. Pemasangan VPS tetap terpisah.

## Tahap 5 · Akses admin publik

**F16.** Di VM lab, DNAT meneruskan port publik 38043/43890 ke listener 22/3389. Kedua port dapat dicapai sebelum VPN aktif. Saat VPN aktif, paket masuk tetap sampai dan balasan menuju WireGuard. [Bukti diagnosis lab](https://github.com/milyarderpro/vpnku/actions/runs/51533778982/job/159266098755)

- [x] **5A · Diagnosis lab.** Reproduksi jalur balasan SSH dan XRDP melalui DNAT di VM Ubuntu 24.04. [F16](PRD.md#f16--akses-admin-publik-opsional)
- [x] **5B · Implementasi.** Pratinjau, izin balasan per layanan, validasi listener dan jalur privat, penolakan konflik Direct, pencabutan serta integrasi timer rollback. Tes kernel membuktikan balasan bertanda melalui DNAT, penolakan sumber lain dan rollback. [Panduan](QUICK_START.md#akses-admin-publik-ipv4-opsional) · [CI kernel](https://github.com/milyarderpro/vpnku/actions/runs/51535909945)
- [x] **Penerimaan lab.** Pada `f7d2154`, 173 unit test dan integrasi kernel lulus. VM membuktikan sesi lama dan login baru SSH serta XRDP publik saat tunnel aktif, putus dan tersambung kembali. Jalur mesh Tailscale, DNS, isolasi SOCKS5, pencabutan, rollback, upgrade aktif dari v1.0.0, dan penyimpanan izin saat boot juga diperiksa. [VM Ubuntu](https://github.com/milyarderpro/vpnku/actions/runs/51535909955/job/159273010079) · [Bukti Tailscale sebelumnya](TESTING.md#firewall-ufw-pr-7)
- [x] **SSH publik di VPS (5B).** Pada `5b80428`, pemilik membuktikan penerusan port 38043 ke 22 dan balasan awal lewat WireGuard. Login publik berhasil setelah izin terbatas diterapkan. Konfirmasi lewat Tailscale berhasil, perlindungan aktif dan tiga profil online. XRDP tetap lewat Tailscale. XRDP publik ditunda.

### 5C · Balasan publik otomatis

- [x] Tiga mode [F16](PRD.md#f16--akses-admin-publik-opsional), pratinjau dan pemulihan dalam transaksi VPN utama, serta penolakan jalur yang belum terverifikasi. Installer membuktikan default Automatic pada pemasangan baru. [Panduan CLI](QUICK_START.md#public-access-untuk-ipv4) · [Unit dan installer](https://github.com/milyarderpro/vpnku/actions/runs/51548951151)
- [x] Lab NAT · Dua alamat klien berhasil memakai TCP dan UDP di port selain SSH. Penghitung paket membuktikan koneksi baru ke IP klien yang sama lewat tunnel saat aktif dan terblokir saat tunnel putus. Firewall pengguna, DNS, kill switch, Direct, SOCKS5, reconnect dan rollback lulus. [CI kernel](https://github.com/milyarderpro/vpnku/actions/runs/51548951151/job/159315957648)
- [x] VM · Upgrade aktif dari `5ad0d17` mempertahankan mode Restricted dan kedua izin lama. Setelah Automatic dikonfirmasi, SSH dan XRDP publik, mesh Tailscale lab, SOCKS5, reconnect, dan boot dengan tunnel mati lulus. [CI VM Ubuntu](https://github.com/milyarderpro/vpnku/actions/runs/51548737026/job/159315230653)
- [x] **Review dan merge.** [PR #13](https://github.com/milyarderpro/vpnku/pull/13) masuk ke `main` sebagai `f34c9f2`. Perbaikan tampilan Automatic dan kompatibilitas JSON lulus [182 tes unit dan integrasi](https://github.com/milyarderpro/vpnku/actions/runs/51550724844).
- [x] **Aktivasi di VPS · 24 Desember 2026.** Upgrade mempertahankan Restricted dan izin SSH lama. Pemilik menjalankan pratinjau, mengaktifkan Automatic dan mengonfirmasi transaksi. Status akhir menunjukkan VPN utama terverifikasi, perlindungan aktif, tiga profil online, DNS OK dan IP berbeda.

- [x] **SSH publik di VPS (5C).** Pemilik berhasil membuka sesi SSH publik baru setelah mengonfirmasi Automatic. XRDP tetap melalui Tailscale.

## Tahap 6 · Profil dan kunci

- [x] **6A** · [F17](PRD.md#f17--kunci-dan-lokasi-wireguard). Private Key Manager, impor lengkap atau tanpa key, migrasi atomik dan pembatasan aktivasi bersama pada CLI, autostart serta reconnect. Tes mencakup pembatalan, konflik, referensi pemulihan, kegagalan simpan dan keluaran bebas rahasia. [Panduan CLI](QUICK_START.md#impor-dengan-atau-tanpa-privatekey) · [Pengujian](TESTING.md#tahap-6a)
- [x] **6B** · Ganti lokasi atau key profil tambahan dengan pratinjau, konfirmasi online dan pemulihan. Tes unit dan lab kernel mencakup konflik sebelum koneksi dihentikan, rollback, SOCKS5, reconnect, autostart dan isolasi. [Panduan CLI](QUICK_START.md#ganti-lokasi-atau-private-key) · [Pengujian](TESTING.md#tahap-6b)
- [x] **Review dan merge** · [PR #14](https://github.com/milyarderpro/vpnku/pull/14) masuk ke `main` pada `3818f32`. [CI kandidat akhir](https://github.com/milyarderpro/vpnku/actions/runs/51563903260) lulus dengan 207 tes unit, integrasi installer dan lab kernel. Perubahan DNS setelah pratinjau membatalkan konfirmasi sebelum layanan dihentikan.
- [x] **Migrasi VPS** · Pada `fb376ac`, pemilik melihat tiga kunci berbeda, masing-masing terhubung ke profil asalnya. Kedua SOCKS5 aktif di port 1081 dan 1082. `vpn status --host-ip` memverifikasi VPN utama, perlindungan aktif, mode Automatic, DNS OK dan tiga profil online dengan IP berbeda.

## Tahap 7 · Menu Gum

Gunakan [desain final](GUM.md) dan [F13–F14](PRD.md#f13f14--menu-gum-opsional). Satu branch dan satu PR untuk 7A dan 7B.

- [x] **7A** · Beranda, koneksi, detail, log, pergantian lokasi dan key tersimpan, label, hapus profil offline, VPN utama, Public Access, SOCKS5 dan autostart memakai operasi CLI yang sama. [Cara pakai](QUICK_START.md#menu-interaktif) · [Bukti uji](TESTING.md#tahap-7a--menu-gum)
  - [x] `vpn list` memakai status antarmuka VPN utama untuk kolom Tunnel. Regresi mencakup link naik, link turun dan kontrak `vpn list --json`.
- [x] **7B** · Menu harian lengkap. [Desain dan contoh layar](GUM.md) · [Bukti uji](TESTING.md#tahap-7b--import-private-keys-exclude-dan-diagnostics)
  - [x] Import dengan pemilih file, saran profil dan port, key otomatis atau pilihan key. Batal sebelum Save tidak meninggalkan profil atau key baru. Save & Connect melaporkan hasil penyimpanan dan koneksi.
  - [x] Private keys mendukung daftar, tambah, detail, ganti nama dan hapus. Input tersembunyi, duplikat terdeteksi, key yang dirujuk terlindungi dan key bernama Back bisa dipilih.
  - [x] Exclude mendukung pencarian aplikasi, aturan IPv4 dan subnet serta perubahan aturan. Save dan Restore memakai ID serta tenggat pemulihan aktual.
  - [x] Diagnostics menampilkan kesehatan VPN, IP publik, IP duplikat, dependensi, proxy dan log.
  - [x] Uji navigasi, batal, izin, kondisi sibuk, input rahasia, pemulihan, JSON v1 tanpa dialog dan kelengkapan paket. Tambahkan bukti Gum di pseudo-terminal dan CI terisolasi.

- [x] **Review dan merge** · [PR #15](https://github.com/milyarderpro/vpnku/pull/15) masuk ke `main` pada `b4e55b1`. [CI](https://github.com/milyarderpro/vpnku/actions/runs/51591814379) untuk `746ac41` lulus uji installer dan kernel. Dari 241 tes unit, 238 lulus dan 3 tes Gum dilewati di CI. Implementer melaporkan seluruh 241 tes lulus secara lokal.
- [x] **Instalasi VPS** · Pemilik memasang `d605dfe` dan Gum 0.17.0. `vpn list` menampilkan ketiga tunnel Active termasuk VPN utama. `vpn status --host-ip` memverifikasi VPN utama, perlindungan aktif, mode Automatic, tiga profil online, DNS OK dan IP berbeda.
- [x] **Beranda VPS** · Tangkapan layar pemilik menunjukkan VPN utama di baris pertama, 3/3 profil online, perlindungan aktif, DNS OK, dua SOCKS5 aktif dan Public Access Automatic. Import profile, Private keys, Exclude dan Diagnostics terlihat di beranda.
- [x] **Diagnostics di VPS** · Pemilik memverifikasi keenam menu pada `7700f8e`. VPN utama terlindungi, DNS OK, IP host cocok dengan VPN utama, lima IP aktif unik, empat SOCKS5 aktif dan dependensi lengkap.

## Tahap 8 · Penyempurnaan opsional

**8A · Prioritas performa** · [Target](PRD.md#performa-pemantauan-banyak-profil) dan [hasil simulasi](TESTING.md#pemantauan-dan-log-tahap-8a)

- [x] Izinkan pembacaan saat monitor rutin berjalan. Periksa ulang keadaan sebelum perubahan eksklusif. Uji pembaca, penulis, pemulihan tertunda, 10 dan 50 profil simulasi.
- [x] Baca jurnal layanan secara paralel dengan batas empat pekerja. Pertahankan penyaringan dan urutan waktu.
- [x] [CI awal 8A](https://github.com/milyarderpro/vpnku/actions/runs/51608378169) lulus. Di VPS `7700f8e`, pemilik merasakan menu lebih ringan tetapi masih mendapat VPN busy saat hendak mengaktifkan vpn05.
- [x] Uji tunggu kunci maksimal tiga detik sebelum membaca detail atau log dan sebelum Connect profil tambahan di menu. Operasi yang sudah dimulai tidak diulang.
- [x] Tampilkan indikator setelah 300 ms untuk permintaan menu dan pembacaan konfigurasi. Uji pemulihan kursor, kerahasiaan argumen, kunci baca laporan dan penolakan perubahan lewat jalur laporan.
- [ ] Verifikasi perbaikan lanjutan di VPS. Ukur respons menu, log, busy saat operasi tulis dan isolasi proxy pada beban nyata di lab.

Kandidat berikutnya adalah percobaan ulang terbatas saat pemeriksaan baca sibuk, status sesi Exclude yang terverifikasi, ganti port dan Settings. Jangan mengulang operasi perubahan otomatis.

**8B · Ruff** · [Perintah uji](TESTING.md#ruff-tahap-8b)

- [x] Rekam baseline pada `152ae45` dengan Ruff 0.17.8. Ada 26 temuan lint dan 71 berkas perlu diformat.
- [x] Tuntaskan lint dan pisahkan commit formatting. Bandingkan struktur sintaks berkas yang diformat.
- [x] Pin versi Ruff di GitHub Actions untuk PR dan push ke `main`. Lint, format, diff dan 256 tes unit lulus di Cloud.
- [ ] Review Technical Lead atas hasil integrasi terisolasi untuk SHA kandidat PR.

**8C.1 · Navigasi dan status per profil** · [Bukti pengujian](TESTING.md#navigasi-profil-tahap-8c1)

- [x] Ukur layar siap menerima input dengan Gum 0.17.0 di PTY untuk 6, 10, 25 dan 50 profil. Bandingkan kunjungan pertama dan ulang, Back/Esc, Diagnostics, Private keys, startup, Refresh, edit label dan Connect.
- [x] Perbarui metadata atau hasil pemeriksaan profil terdampak setelah aksi lokal. Pertahankan status profil lain, perbandingan IP dan waktu pemeriksaan masing-masing. Refresh, diagnosis dan perubahan global tetap memakai pemeriksaan lengkap.
- [x] Buktikan pembacaan aman setelah kegagalan atau data usang, satu percobaan per aksi tulis, validasi izin backend, dan perilaku Gum. Seluruh 264 tes unit lulus di Cloud.
- [x] Regresi review PR #21 lulus untuk perubahan endpoint dan key lintas sesi dengan port tetap, serta pembukaan ulang tanpa pemeriksaan jaringan tambahan. Seluruh 268 tes unit lulus di Cloud.
- [x] Review Technical Lead atas [PR #21](https://github.com/milyarderpro/vpnku/pull/21) dan bukti CI lulus di `b775d72`.
- [x] [Uji navigasi 8C di VPS](ROADMAP_VPS.md) diterima pemilik pada `5600948`.
- [ ] Ukur waktu buka profil di VPS dalam milidetik. Hasil pengguna sejauh ini berupa penilaian langsung.

**8C.2 · Aksi profil dan notifikasi** · [F13–F14](PRD.md#f13f14--menu-gum-opsional) · [Desain Gum](GUM.md#profil-vpn) · [Bukti pengujian](TESTING.md#aksi-profil-tahap-8c2)

- [x] Connect, Disconnect, Restart, Start/Stop proxy dan autostart yang jelas cukup satu pilihan. Tampilkan dampak putus sesi sebelum memilih. Autostart ambigu tetap meminta pilihan eksplisit.
- [x] Edit label cukup input. Setelah pilihan lokasi/key, satu Apply offline dengan pratinjau dan token. Penggantian online tetap dikonfirmasi dan memakai pemulihan backend.
- [x] Sukses rutin tampil di halaman profil sampai navigasi berikut. Fokus awal setelah perubahan aman untuk Enter berulang. Kegagalan, peringatan, laporan penting dan konfirmasi tindakan berisiko tetap tersedia.
- [x] Buktikan alur, fokus dan tindakan berisiko dengan Gum/PTY. Uji juga gagal sebagian dan Unverified. Uji satu penulisan dan pembacaan hanya pada profil terdampak, pertahankan spinner 300 ms, batas tunggu lock, validasi backend, kerahasiaan key dan kontrak CLI/JSON.
- [x] Tes terarah, suite unit akhir, Ruff dan pemeriksaan diff lulus.
- [x] Review Technical Lead [PR #23](https://github.com/milyarderpro/vpnku/pull/23) lulus pada kode `6c92037`. [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51742192062) dan [integrasi Ubuntu](https://github.com/milyarderpro/vpnku/actions/runs/51742192693) lulus pada SHA yang sama.

**8C.3 · Import, Private keys dan navigasi** · [Panduan Gum](GUM.md) · [Serah terima](../HANDOVER.md) · [Bukti pengujian](TESTING.md#impor-dan-pengelolaan-key-tahap-8c3)

- [x] Satu Review & Save. Edit mempertahankan isian. Cancel mengakhiri impor tanpa menyimpan profil atau key baru. Esc kembali ke langkah sebelumnya.
- [x] Pertahankan saran nama/port, key otomatis atau pilihan key, validasi duplikat dan satu profil aktif per key. Bedakan simpan berhasil dari koneksi gagal tanpa impor ulang.
- [x] Add/Rename kembali ke konteks asal, termasuk pemilih key saat impor. Delete tetap dikonfirmasi dan referensi terlindungi. Esc naik satu tingkat dengan fokus pada pilihan sebelumnya atau pilihan aman setelah perubahan.
- [x] Uji alur berhasil, batal, konflik, gagal sebagian, fokus Gum/PTY dan kontrak CLI/JSON lulus. Pengujian memastikan spinner dan cakupan pembacaan 8C.1–2. Suite akhir, Ruff dan diff lulus.
- [x] R1 · Fokus daftar lengkap kembali ke pilihan terakhir dan panah langsung berpindah. Search membuka saringan kosong. Regresi Gum/PTY dan suite 291 tes lulus. [Reproduksi dan hasil](../HANDOVER.md#revisi-8c3--r1)
- [x] Review akhir [PR #24](https://github.com/milyarderpro/vpnku/pull/24) lulus. Dua regresi Gum/PTY dan [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51746466181) lulus di `7670449`. [Bukti integrasi](https://github.com/milyarderpro/vpnku/actions/runs/51745187610) di `9b468c7` tetap berlaku.

## Tahap 4 · Exclude App

Riwayat [F08](PRD.md#penerimaan-exclude-app) · PR #9 dan #10 sudah digabung. Pertahankan batas cakupan yang belum terbukti.

- [ ] **4A · Implementasi.** Pilih aplikasi terinstal lewat CLI yang ada, simpan aturan, lalu buka seperti biasa di XFCE dengan profil bawaan. Dukung beberapa aplikasi sekaligus dan pencabutan per aplikasi. Gunakan mekanisme umum tanpa daftar merek. Pakai kembali komponen Direct dan pertahankan aturan lama. [Panduan dan batas peluncuran](EXCLUDE_APP.md)
- [ ] **4B · Verifikasi.** Uji perubahan secara lokal dan di lab yang ada. Buktikan isolasi dua sesi, DNS, kill switch, pencabutan dan pemulihan dengan proses uji. Gunakan satu kandidat akhir untuk CI dan review. Ulangi hanya bila hasil gagal, ada perubahan terkait atau bukti penting belum tersedia.

- [x] Deteksi ID desktop, penggantian dan pemulihan entri menu, serta rollback tanpa mengganggu sesi lain lulus tes unit terkait. Konfigurasi dan mode lama tetap tercakup tes.
- [x] Lab jaringan membuktikan dua sesi aktif saat tunnel utama tersambung dan putus, isolasi DNS dan IPv6, pencabutan satu sesi, dan pemulihan. [Bukti CI](https://github.com/milyarderpro/vpnku/actions/runs/51342270744)
- [x] VM XFCE membuka Chrome dari entri desktop biasa dan menampilkan IP asli lab saat aplikasi Direct lain aktif. Pencabutan dan pembersihan sesi juga berhasil. [Bukti VM](https://github.com/milyarderpro/vpnku/actions/runs/51347062848/job/158632742439)
- [x] Regresi review PR #9 memeriksa penolakan executable dan argumen yang tidak cocok sebelum perubahan jaringan, serta deteksi launcher tertinggal di lokasi default dan XDG yang tercatat.
- [x] Tes unit salinan Desktop XDG dan launcher panel dengan nama berbeda, pemulihan argumen dan izin, perubahan pengguna, serta salinan baru lulus. [Catatan tes](TESTING.md#f08--salinan-xfce)
- [ ] Verifikasi Chrome native lewat menu, desktop, panel dan salinan baru di VM, termasuk isolasi, proses lama dan pemulihan. Periksa kompatibilitas aturan saat upgrade.
- [ ] Cocokkan seluruh hasil CI dengan kandidat terakhir sebelum merge. Cakupan lain dan jeda pemantau masih terbuka dalam F08.

- [x] Cek pemilik pada `8c38108` · Chrome dari menu XFCE memakai IPv4 asli VPS. [Batas bukti desktop](ROADMAP_VPS.md#10-exclude-aplikasi-ip-dan-subnet)

Jangan membuat tahap terpisah per merek atau cara buka. Laporkan batas nyata dan dampaknya. Jangan mempersempit F08 diam-diam. Setelah kriteria terpenuhi, minta persetujuan merge tanpa audit ulang seluruh proyek.

## Bukti awal VPS sebelum Tahap 4

- [x] Data pengguna · Ubuntu 24.04.5 LTS, satu rute default IPv4 statis melalui gateway LAN privat /24, systemd-networkd dan systemd-resolved aktif. NetworkManager tidak aktif. Gunakan topologi ini di lab. Dukungan gateway publik di luar cakupan VPS ini.
- [x] Layanan · SSH, XRDP, Tailscale dan Docker aktif. Bridge docker0 sudah ada dengan status linkdown. Unit systemd UFW sebelumnya dilaporkan aktif, tetapi `sudo ufw status verbose` menunjukkan UFW inactive. Unit `nftables.service` loaded, inactive dan disabled. Berkas konfigurasinya memuat `flush ruleset`.
- [x] Firewall lab · Preview dan aktivasi menolak nftables.service yang disabled/inactive. UFW aktif lulus reload, boot, SSH lab dan pemulihan kondisi awal dengan mask permanen manual. [Prosedur](QUICK_START.md#6-lihat-pratinjau-vpn-utama) · [Bukti](TESTING.md#regresi-dns-gateway-docker-dan-ufw)
- [x] Firewall lab PR #7 · Matriks UFW aktif dan nonaktif lulus pada `8f2bfd4`. [Bukti](TESTING.md#firewall-ufw-pr-7)
- [x] Pratinjau · Tampilkan penghalang firewall yang bersamaan, recovery boot, stub resolver, transport profil dan `rp_filter` tanpa perubahan sistem. Pada `9583ff9`, [integrasi](https://github.com/milyarderpro/vpnku/actions/runs/51282007454) dan [kedua skenario boot](https://github.com/milyarderpro/vpnku/actions/runs/51282007311) lulus. Pembaruan berikutnya telah terpasang di VPS.
- [x] Konfirmasi pengguna · SSH dan Remmina ke XRDP memakai IP Tailscale. Docker hanya terpasang, belum digunakan dan tidak ada kontainer berjalan. Ini mencatat kondisi awal, pengujian akses saat VPN aktif masih terbuka.

## Syarat merge Tahap 2B.2 dan 2C

[PR #5](https://github.com/milyarderpro/vpnku/pull/5) sudah digabung lewat `305522f`.

- [x] DNS · Rule penghentian mendahului LAN dan Direct. Di VM, firewall menolak probe DNS yang terikat ke uplink ketika tunnel turun dan tabel guard utama hilang. TAP melihat trafik DNS pada kontrol awal dan nol paket DNS pada kondisi terblokir. Direct aplikasi tetap lulus.
- [x] Gateway · Gateway privat statis lulus aktivasi, boot, SSH lab, pelepasan dan rollback. Preview dan aktivasi menolak gateway publik. Installer terisolasi membuktikan upgrade yang ditolak mempertahankan instalasi lama.
- [x] Docker · Bridge yang muncul setelah aktivasi kehilangan rute balik meski trafik keluar memakai NAT tunnel. TAP melihat nol kebocoran pada skenario VM, termasuk saat tunnel turun. Bridge standar dan restart Docker lulus. Dukungan dinamis masuk backlog.
- [x] Kandidat kode `add2e54` lulus 131 tes unit dan dua workflow GitHub Actions. Syarat teknis merge tahap terpenuhi. [Bukti](TESTING.md#regresi-dns-gateway-docker-dan-ufw)

## Tahap 1 · Pertahankan yang sudah bekerja

- [x] 1A–1C · Instalasi, profil WireGuard independen, proxy lokal tetap, DNS dan pemeriksaan IP.
- [x] 1D · Tes teknis terisolasi, perbaikan A1–A5 termasuk kegagalan ganda dan verifikasi shutdown vpn01 di PC.
- [x] 1E · CLI ringkas, log, JSON dan verifikasi tampilan PC.
- [x] Pengguna mencocokkan dua IP browser dan menguji putus-sambung vpn01. Kedua proxy sudah memakai versi relay yang diperbarui.

Bukti ada di [pengujian](TESTING.md) dan [audit](AUDIT_TAHAP_1.md). Jangan mengulang audit atau seluruh Tahap 1 tanpa perubahan yang terkait. Pertahankan hasil PC sebagai bukti pengembangan saja.

## Tahap 2 · Fitur inti VPN

### 2A · Pemulihan sebelum mengubah rute · F09–F10

- [x] Kode dan simulasi untuk satu transaksi **berkas penanda**. Pratinjau, ID, timer 180 detik, konfirmasi, pembatalan, pemulihan darurat, konflik ID dan perubahan ID boot simulasi. [Bukti](TESTING.md#tahap-2a).
- [x] [Panduan offline](QUICK_START.md#5-pemulihan-lokal-tahap-2a) dan tes installer tanpa aktivasi boot otomatis.

Tahap 2A hanya menguji penanda. Pengujian timer jaringan dan boot nyata ada di [lab VM 2B.2](TESTING.md#vm-ubuntu-server-2404).

### 2B.1 · Pratinjau saja · F06, F09–F10, F13

- [x] `vpn main NAMA --dry-run` menampilkan dampak pada jalur umum, DNS, IPv6, Docker bridge, SSH, Tailscale, dan proxy dalam teks dan JSON. Profil proxy, konflik rute atau penanda, dan kondisi penting yang belum bisa dipastikan ditolak.
- [x] Tes data tiruan mencakup kondisi didukung, konflik, informasi tidak lengkap, dan penolakan tanpa `--dry-run`. Tes memastikan pratinjau berjalan tanpa penulisan, pemanggilan operasi perubahan, atau cek IP eksternal. [Bukti](TESTING.md#tahap-2b1)

[Panduan pratinjau](QUICK_START.md#6-lihat-pratinjau-vpn-utama). Pengujian jaringan di VM masuk cakupan 2B.2.

### 2B.2 · VPN utama dan kill switch di lingkungan terisolasi · F03, F06–F07, F09–F11

- [x] Gunakan jurnal, ID, dan timer 2A untuk transaksi VPN utama. Tes mock mencakup gagal di tengah aktivasi, batas waktu, konfirmasi, dan percobaan ulang pemulihan. Uji kernel membuktikan rollback dan pelepasan setelah konfirmasi mengembalikan rute, DNS lab, dan firewall awal.
- [x] Pasang guard nftables milik aplikasi sebelum rute. Uji hostname, blokir IPv6 luar, jalur host dan bridge, dua proxy independen, putus manual, pemulihan, peer diam, serta sesi lama dan baru. Rute Tailscale mesh diuji dengan antarmuka tiruan. Status perlindungan tampil terpisah di CLI dan JSON. [Bukti](TESTING.md#tahap-2b2)
- [x] Audit 2B.2 · Hapus isolasi darurat, ukur IP host secara mandiri dan bandingkan aturan nftables dengan kebijakan yang diharapkan. Regresi unit dan simulasi migrasi lulus. [Bukti](TESTING.md#perbaikan-audit-2b2)
- [x] Uji ulang kernel dan installer setelah audit. [Bukti GitHub Actions](TESTING.md#perbaikan-audit-2b2).
- [x] Di VM Ubuntu Server, picu kegagalan guard saat boot. Console serial tetap bisa dipakai, trafik uji host dan kontainer terblokir. Pulihkan konfigurasi dari console dan periksa boot berikutnya.
- [x] Buktikan guard aktif sebelum systemd-networkd, timer systemd berjalan sendiri setelah CLI ditutup, DNS systemd-resolved, login SSH baru di LAN lab, kontainer dan restart Docker. [Bukti VM](TESTING.md#vm-ubuntu-server-2404).
- [x] Perbaikan final F1–F3 · Regresi mock untuk status, kompatibilitas nftables dan pelepasan guard lulus.
- Pemulihan guard dan restart Docker lulus di VM. [Bukti audit final](TESTING.md#audit-final-2b2-dan-2c)
- Tindak lanjut review R1–R3 mencakup keamanan upgrade, rute publik spesifik, dan probe Docker sebelum SSH. [Cakupan dan bukti](TESTING.md#tindak-lanjut-review-independen)

### 2C · Pengecualian · F08

- [x] Kode dan tes unit untuk satu pengelola aturan untuk `vpn exclude add app|ip|subnet NILAI`, `list`, `enable`, `disable` dan `remove`. Validasi sebelum penerapan. Gunakan pemulihan jaringan 2B.2 untuk perubahan berisiko.
- [x] Kode dan tes mock berbagi logika `vpn run direct APLIKASI` dengan aturan tersimpan `vpn exclude launch ID`. Jalankan sebagai pengguna asal, jangan timpa peluncur bawaan. Tolak proses lama yang jalurnya tidak bisa dipastikan.
- [x] 116 tes unit lulus setelah perbaikan audit 2B.2–2C. Cakupan tambahan meliputi rollback serentak, status IP host, SSH di LAN, konflik pratinjau dan pemeriksaan koneksi aplikasi. [Hasil dan batas bukti](TESTING.md#tahap-2c).
- [x] Lab kernel menguji namespace aplikasi, IP dan subnet, DNS, pencabutan sesi dan dua SOCKS5. Peluncuran aplikasi desktop disimulasikan.
- [x] VM Ubuntu Server menguji SSH saat subnet Direct mencakup LAN dan pemeriksaan DNS serta HTTPS aplikasi saat Docker memblokir atau mengizinkan jalur. Proses grafis diganti dengan `sleep`.

- [x] F08 · Chrome native lulus di VM XFCE/XRDP dengan izin forwarding sementara khusus lab. Sandbox, IP dan DNS, isolasi VPN dan SOCKS5, pencabutan dan cleanup lulus. Kebijakan Docker bawaan menolak peluncuran tanpa kebocoran. [Bukti PR #8](TESTING.md#chrome-direct-pr-8)
- [x] Izin forwarding otomatis khusus sesi Chrome Direct lulus pada kebijakan Docker bawaan. VM membuktikan penolakan firewall eksternal, cleanup dan pemulihan aturan tertinggal. [Bukti forwarding otomatis](TESTING.md#forwarding-otomatis-chrome-direct)

## Tahap 3 · Rilis MVP VPS Ubuntu XFCE

[PR #6](https://github.com/milyarderpro/vpnku/pull/6) sudah digabung lewat `a0670ff`. Isi kode identik dengan `8ec7b21`. Lihat [bukti lab](TESTING.md#tahap-3).

- [x] F01, F13–F15 · 141 tes unit lulus. Lab menguji instalasi ulang, upgrade, pencopotan dengan profil tetap tersimpan dan penolakan akun tanpa izin.
- [x] F03–F08 · Lab menguji dua SOCKS5, DNS, Direct IP dan subnet serta aplikasi uji X11 di XFCE melalui XRDP. Pemilihan Wayland diuji dengan tes unit.
- [x] F09–F10 · VM menguji pemulihan 180 detik, reboot sebelum konfirmasi, konfirmasi bertahan setelah boot dan pelepasan lewat konsol tanpa internet.
- [x] F12 · Lab menguji autostart pilihan, sambung ulang dan perlindungan saat boot tanpa endpoint. Tes unit memeriksa putus manual.
- [ ] Buktikan konsol provider independen, kompatibilitas firewall dan pemulihan di VPS uji.
- [ ] Buktikan sesi dan login baru SSH serta XRDP melalui Tailscale nyata saat aktivasi, putus, sambung ulang dan login baru setelah boot.
- [x] Jenis sesi XFCE melalui XRDP terkonfirmasi X11 dengan DISPLAY `:10.0`.
- [x] F08 · Pemilik memverifikasi IPv4 Chrome Direct dan Chrome biasa di [VPS target](ROADMAP_VPS.md#10-exclude-aplikasi-ip-dan-subnet) pada `ad1c784`.
- [ ] Tuntaskan penerimaan Exclude App umum lewat [Tahap 4](#tahap-4--exclude-app).
- [ ] Lengkapi catatan [syarat rilis VPS](PRD.md#keputusan-terpisah) yang belum terbukti. Jangan ulang aktivasi atau menguji gangguan di PC kerja maupun VPS aktif.

- [x] Installer v1.2.1 · Tunggu maksimal 30 detik bila changes.lock sedang dipakai, lalu laporkan bila tetap sibuk. Pertahankan pemeriksaan transaksi pemulihan.

**Backlog setelah MVP VPS** · Topologi tambahan, konektivitas bridge baru dan fitur Tailscale di luar kebutuhan admin. Pertahankan perlindungan trafik meski fitur ditunda.

## Pengujian manual 1Browser oleh pengguna

**Hanya pengguna** · AI tidak membuka, menjalankan, mengatur atau menguji 1Browser di PC maupun VPS. Berikan alamat proxy dan hasil CLI. Pengguna menguji browser bila perlu, tanpa menahan pekerjaan teknis lain.

- [ ] Bukti tambahan untuk klaim isolasi browser meliputi DNS, WebRTC, IPv6, UDP/QUIC, sesi saat proxy atau tunnel mati terpisah, restart, ganti lokasi dan akses port dari perangkat lain. Lihat [panduan manual](TESTING.md#pengujian-manual-1browser-oleh-pengguna).

## Distribusi CLI · F01 dan F15

- [x] Tes unit lokal memeriksa digest, tipe rilis, path arsip, sintaks dan konfirmasi CLI.
- [ ] Uji paket di VM Ubuntu, update, pencopotan dan regresi jaringan pada CI.
- [x] [Verifikasi unduhan publik v1.1.0](https://github.com/milyarderpro/vpnku/actions/runs/51765217319) lulus di Ubuntu 24.04.

## Persiapan rilis v1.1.0

[PR #26](https://github.com/milyarderpro/vpnku/pull/26) · [Catatan rilis](RELEASE_NOTES_V1.1.0.md) · [Prosedur dan bukti paket](TESTING.md#paket-rilis-stabil)

- [x] Sinkronkan versi CLI, menu Gum, dan metadata Python. Selaraskan panduan instalasi satu perintah dan kebutuhan Gum.
- [x] Cocokkan 65 berkas ZIP dengan manifest dan checkout. Lulus pemeriksaan CRC dan pemindaian pola rahasia.
- [x] Verifikasi instalasi baru di GitHub Actions dengan systemd asli dan jaringan privat. [Bukti instalasi baru](https://github.com/milyarderpro/vpnku/actions/runs/51763258895/job/160023196241)
- [x] Verifikasi upgrade dan pengulangan upgrade dari ZIP resmi v1.0.0. Profil, key, port SOCKS5, VPN utama, autostart, Exclude, dan perilaku Public Access lama tetap tersimpan. [Bukti upgrade](https://github.com/milyarderpro/vpnku/actions/runs/51763258895/job/160023196645)
- [x] Review Technical Lead lulus pada `89bac44`. [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51763442358) dan [kedua job paket](https://github.com/milyarderpro/vpnku/actions/runs/51763442435) lulus. ZIP identik pada kedua job dan isi 65 berkas cocok dengan Git.
- [x] [v1.1.0 terbit](https://github.com/milyarderpro/vpnku/releases/tag/v1.1.0) di `eddaf9e` dengan izin pemilik. Digest kedua aset cocok. [Skrip Pages dan unduhan publik](https://github.com/milyarderpro/vpnku/actions/runs/51765217319) lulus di Ubuntu terisolasi.
