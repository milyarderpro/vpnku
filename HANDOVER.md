# VPNku · Serah terima Technical Lead

Baca [aturan proyek](AGENTS.md) dan [Issue aktif](https://github.com/milyarderpro/vpnku/issues/42). Gunakan satu file ini lintas sesi lokal dan Cloud. Ganti status lama saat ada progres penting, keputusan, merge, deployment atau menjelang batas konteks. Tulis juga pekerjaan belum terkirim dan hambatan. Jangan menyalin rahasia, alamat pelanggan atau log mentah.

## Mulai di sini · [v1.3.1](https://github.com/milyarderpro/vpnku/milestone/2)

- [Draft PR #44](https://github.com/milyarderpro/vpnku/pull/44) memakai `codex/v131` ke main. Implementasi #42 berangkat dari `b660ec3` yang disinkronkan dari origin.
- **[#42](https://github.com/milyarderpro/vpnku/issues/42) R1 lanjutan · tunggu review TL**. Basis origin `8bf7762`. R2 dan empat aksi manual sudah lulus review TL. Kini `proxy.start` wajib memeriksa prioritas sebelum publikasi Off, termasuk jadwal, recovery, Autostart, penggantian konfigurasi dan port serta rollback. Lab memeriksa sesi lama, koneksi baru dan tetangga saat publikasi setelah IP berubah pada restart terjadwal.
- **Verifikasi kandidat** · Regresi gagal sebelum perbaikan pada restart terjadwal dan recovery proxy. 50 tes terarah lulus. Suite lokal sekali (354, 13 dilewati tanpa Gum) menemukan tiga error mock perubahan profil. Setelah penyesuaian mock, 10 tes modul itu lulus. Ruff dan format lulus. Periksa [CI PR #44](https://github.com/milyarderpro/vpnku/pull/44/checks) pada SHA kandidat untuk suite, SOCKS5 dan VM main-controls sebelum persetujuan.
- **Bukti** · [Integrasi SOCKS5](https://github.com/milyarderpro/vpnku/actions/runs/52128808857) dan [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/52128808865) lulus. Implementer melaporkan 353 tes lokal. Run boot kandidat dibatalkan. Gunakan [bukti boot 7e4ff77](https://github.com/milyarderpro/vpnku/actions/runs/52120420759) untuk jalur yang tidak berubah.
- **Sebelum rilis** · [VM penuh terdahulu](https://github.com/milyarderpro/vpnku/actions/runs/52118870794) gagal pada Exclude Chrome karena Busy dan late-bridge-down yang mengharapkan blokir setelah Disconnect manual. Cocokkan ekspektasi lama dengan F12. Hasil main-controls tidak mencakup kedua skenario.
- **Menunggu review #42** · [#43 Navigasi Gum](https://github.com/milyarderpro/vpnku/issues/43) sesuai [desain disetujui](docs/GUM.md#navigasi-ringkas). Setelah kedua review, tunggu arahan TL untuk kandidat rilis. Tidak ada perubahan key WireGuard atau backlog lain dalam cakupan ini.

## Rilis v1.3.0

- [v1.3.0](https://github.com/milyarderpro/vpnku/releases/tag/v1.3.0) sudah menjadi rilis stabil. [PR #36](https://github.com/milyarderpro/vpnku/pull/36) digabung ke main, tag menunjuk `9b582e2`. [Milestone v1.3.0](https://github.com/milyarderpro/vpnku/milestone/1) ditutup dengan ketiga Issue selesai.
- **Review [#37](https://github.com/milyarderpro/vpnku/issues/37) lulus** · `6dd596d` lulus [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/52067962485) dan [integrasi](https://github.com/milyarderpro/vpnku/actions/runs/52067962645). Batas 3/3 dan dua sesi tetangga terverifikasi di lab. Saat urutan koneksi belum diketahui setelah upgrade, hasil Unverified mencegah restart sembarang. Bukti lengkap ada di Issue.
- **Review [#38](https://github.com/milyarderpro/vpnku/issues/38) lulus** · `6cb51bc` lulus [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/52082192030) dan [integrasi](https://github.com/milyarderpro/vpnku/actions/runs/52082192056). Aktivasi pertama Off. Upgrade mempertahankan On, Off dan On untuk konfigurasi lama tanpa nilai. Bukti lengkap ada di Issue.
- **Review [#41](https://github.com/milyarderpro/vpnku/issues/41) lulus** · `27ca76a` lulus [CI paket](https://github.com/milyarderpro/vpnku/actions/runs/52088072689), [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/52088072568) dan [integrasi](https://github.com/milyarderpro/vpnku/actions/runs/52088072615). Instalasi baru, upgrade resmi v1.2.1 dan reproduksi lokal dari SHA kandidat cocok dengan SHA-256 ZIP `cf216ed8f5c117f3832e8bba140747a93235d23251b38227a51348ce63f4fe4a`.
- **Verifikasi publik lulus** · API latest mengembalikan v1.3.0. ZIP publik dan digest GitHub cocok dengan SHA-256 kandidat #41. [Pages](https://milyarderpro.github.io/vpnku/) dan install.sh sama persis dengan berkas rilis.
- **VPS sudah memakai v1.3.0** · Pemilik mengonfirmasi checksum dan versi setelah update. VPN utama online, Kill Switch Off, Public Access Automatic. DNS OK pada seluruh 9 profil online dari 14. Dua profil tambahan terdeteksi memakai IP yang sama. Tidak ada bukti bahwa upgrade mengubah pilihan Kill Switch.
- **Auto Resolve di VPS** · Setelah upgrade, tiga profil aktif saling mendeteksi sebagai duplikat. JSON ketiganya menunjukkan enabled, unverified, pending=false dan 0/3. Pada v1.3.0 satu waktu mulai tunnel yang hilang cukup untuk menunda seluruh grup (F18). Sesi lama sebelum upgrade mungkin penyebabnya. Pemilik lalu me-restart dua profil secara berurutan. Keduanya mendapat IP baru yang sama, berbeda dari profil ketiga. Pada pemeriksaan berikutnya, pesan VPN busy hilang setelah dicoba ulang. Kedua profil melaporkan On dan Unique, dan vpn check --duplicates memastikan seluruh IP aktif berbeda. Konflik selesai. Keluaran ini tidak membuktikan profil mana yang direstart otomatis atau jumlah percobaannya. [Panduan](docs/QUICK_START.md#auto-resolve-duplicate-ip).
- Verifikasi lokal #41 lulus untuk 347 tes, termasuk Gum di PTY, serta metadata wheel v1.3.0, Ruff dan sintaks Bash dan JavaScript Pages. Perubahan runtime dari `6cb51bc` terbatas pada konstanta versi. Bukti jaringan #37 dan #38 tetap berlaku.
- Pakai kembali bukti boot untuk pilihan Kill Switch yang sudah tersimpan dari [9B](docs/TESTING.md#tahap-9b--kendali-vpn-utama) dan bukti jadwal saat reboot dari [9C](docs/TESTING.md#tahap-9c--scheduled-reconnect). Jalur boot membaca pilihan tersimpan dengan fallback On untuk berkas lama seperti sebelumnya.
- Di luar rilis ini ada [#39 timeout SOCKS5](https://github.com/milyarderpro/vpnku/issues/39) dan [#40 vpn logs lambat](https://github.com/milyarderpro/vpnku/issues/40). Keduanya masih perlu diagnosis jika diprioritaskan.
- Technical Lead lokal mengurus GitHub dan review. Pemilik menyetujui merge, publikasi dan deployment secara terpisah. Plan lama menjadi arsip.

## Riwayat v1.2.1

- [PR #34](https://github.com/milyarderpro/vpnku/pull/34) di `codex/fix-v121` berangkat dari `6f25ac3`. Kedua bug berhasil direproduksi. Status utama mengikuti perlindungan aktual. Installer menunggu changes.lock hingga 30 detik dan tetap memeriksa recovery.
- 333 tes lulus termasuk Gum/PTY. Cloud memakai wg dari paket Debian di direktori sementara lewat SYSTEM_PATH khusus proses tes. Ruff, format, Bash dan diff bersih. [Checklist](docs/IMPLEMENTATION_PLAN.md#kandidat-v121) · [Catatan](docs/RELEASE_NOTES_V1.2.1.md)
- **Review TL lulus** · Pada `0d2b987`, [CI pemasangan dan upgrade v1.2.0](https://github.com/milyarderpro/vpnku/actions/runs/51983727044) serta [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51983727041) lulus. SHA-256 ZIP hasil reproduksi sama dengan log kedua job, `117fc7a542eb60b3b39e90e04c038df06f9db9bb440f2ffb1bc4f4ffcd5a8588`. Bukti kernel dan boot tetap dari `192c529`.
- **Rilis stabil** · PR #34 masuk main di `920b720`. [v1.2.1](https://github.com/milyarderpro/vpnku/releases/tag/v1.2.1) terbit sebagai Latest dengan tag pada commit itu. Installer Pages cocok dengan tag. ZIP dan checksum publik cocok dengan [artefak teruji](https://github.com/milyarderpro/vpnku/actions/runs/51983727044/artifacts/17925412536) dan digest API.
- **Pemasangan VPS terkonfirmasi** · Pemilik menjalankan `vpn update` dan memverifikasi v1.2.1 serta SHA-256 OK. IP host sama dengan VPN utama, Kill Switch On dan Public Access Automatic. Sembilan dari 14 profil online dengan DNS OK dan IP unik. Laporan ini mencakup kondisi Online. Tampilan setelah Disconnect dan waktu tunggu saat installer sibuk sudah diuji secara terisolasi. Tidak perlu memutus koneksi untuk mengulang tes.
- **Penutupan v1.2.1** · Pemilik menyetujui merge [PR dokumentasi #35](https://github.com/milyarderpro/vpnku/pull/35). Setelah merge, gunakan `main` sebagai acuan. Tidak ada pekerjaan rilis yang tertunda.

## Riwayat v1.2.0

- **Rilis stabil** · Pemilik menyetujui merge [PR #31](https://github.com/milyarderpro/vpnku/pull/31) dan publikasi [VPN Manager v1.2.0](https://github.com/milyarderpro/vpnku/releases/tag/v1.2.0). Tag menunjuk ke commit merge `a602d96` di main. Rencana #32 sudah diserap di #31.
- **Verifikasi publik lulus** · API GitHub mengembalikan v1.2.0 sebagai Latest. Unduhan anonim ZIP dan checksum identik dengan artefak CI 17915855538. Digest kedua aset cocok. [Installer Pages](https://milyarderpro.github.io/vpnku/install.sh) sama dengan docs/install.sh pada tag.
- **VPS diperbarui** · Pemilik mengonfirmasi `vpn update` berhasil pada percobaan kedua, SHA-256 OK, versi 1.2.0 dan Gum 0.17.0. Host memakai jaringan bawaan, enam dari sepuluh profil online dengan DNS OK dan IP unik. vpnmain offline. Saat itu belum ada peran utama.
- **Aktivasi VPS berhasil** · Pemilik sudah mengaktifkan dan mengonfirmasi vpnmain. IP host sesuai dengan VPN utama, Kill Switch On dan Public Access Automatic. Tujuh profil online dengan DNS OK, IP unik dan enam IP profil tambahan tetap sama. Sesi admin awal berfungsi. Pemilik mengonfirmasi login SSH publik baru berhasil saat VPN utama aktif.
- **Disconnect VPS terverifikasi** · IP host kembali ke IP asli dengan Default network dan Kill Switch On. Enam profil tambahan tetap online dengan IP sama dan DNS OK. Pemilik mengonfirmasi perpindahan ke id-jak dan IP Indonesia sebelum Disconnect.
- **Scheduled Reconnect di VPS** · Pemilik mengonfirmasi uji timer lewat `vpn menu` berhasil. Perubahan IP dan pengaturan akhir jadwal tidak dilaporkan.
- **Temuan pelaporan v1.2.0** · Simulasi tanpa jaringan membuktikan admin._main_health mengembalikan blocked dan main_vpn_blocked saat protection=default, link_up=false dan desired_up=false. output.py juga memilih Host Main VPN hanya dari keberadaan profil. Koreksi status CLI dan JSON, cek Gum, pertahankan blokir nyata dan jangan mengubah rute.

- **Review 9A lulus dengan satu koreksi kecil** · Pada `4386281`, retry berlanjut, Disconnect membatalkan retry, perbaikan proxy menjaga tunnel sehat dan guard utama bertahan. [Integrasi Ubuntu](https://github.com/milyarderpro/vpnku/actions/runs/51901968505) dan [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51901968475) lulus pada SHA itu. Cloud melaporkan 310 tes lulus. Stop timeout dan cgroup diuji lewat simulasi. [Bukti 9A](docs/TESTING.md#tahap-9a--auto-reconnect-dan-stabilitas)
- **Review 9B lulus · R1 ditutup di `43ac1e8`** · Integrasi kernel, VM Ubuntu dan Ruff lulus pada `43b7c01`. Koreksi jeda 9A diterima. [Bukti 9B](docs/TESTING.md#tahap-9b--kendali-vpn-utama)
- **R1 · Autostart setelah Disconnect** · Regresi pada `71c3b2b` membuktikan timer melewati retry saat key bebas karena permintaan koneksi masih tercatat sebagai Disconnect dari boot sebelumnya. Tick Autostart kini menyimpan permintaan boot sebelum memeriksa key. Regresi memverifikasi pemulihan dengan Kill Switch On dan Off, prioritas Disconnect baru, Autostart Off, dan status profil tetangga. Implementer melaporkan 323 tes lokal lulus. TL memeriksa perubahan dan tiga regresi serta memverifikasi CI pada `43ac1e8`. [Kernel](https://github.com/milyarderpro/vpnku/actions/runs/51949678066) · [Boot Ubuntu](https://github.com/milyarderpro/vpnku/actions/runs/51949678133) · [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51949678064)
- **9C · Scheduled Reconnect** · `vpn schedule PROFIL [status|off|INTERVAL]` dan menu **Reconnect** memakai timer yang sudah ada untuk VPN utama dan profil tambahan. Interval disimpan per profil. Setelah Disconnect, jadwal menunggu profil tersambung kembali. Kegagalan beralih ke pemulihan 9A. [Panduan](docs/QUICK_START.md#scheduled-reconnect) · [Bukti 9C](docs/TESTING.md#tahap-9c--scheduled-reconnect)
- **Bukti kandidat 9C `192c529`** · 331 tes lokal lulus, termasuk 12 tes Gum/PTY. CI membuktikan restart terlindungi saat Kill Switch Off, proxy yang sengaja dihentikan, sesi tetangga dan jadwal yang tersimpan setelah reboot. [Integrasi kernel](https://github.com/milyarderpro/vpnku/actions/runs/51954249041) · [VM Ubuntu](https://github.com/milyarderpro/vpnku/actions/runs/51954249033) · [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51954249087)
- **Review 9C lulus** · TL memeriksa jadwal, Disconnect, penanganan kegagalan lewat 9A dan perlindungan saat restart VPN utama. Ketiga CI di atas cocok dengan `192c529`. Selisih ke `079d692` hanya dokumentasi. Tidak ada temuan penghambat 9C.
- **Penutupan Tahap 9** · Metadata aplikasi, panduan CLI dan Gum, sumber GitHub Pages, serta catatan perubahan sudah memakai v1.2.0. Workflow kandidat membangun satu ZIP untuk pemasangan baru dan upgrade dari v1.1.1 resmi. [Catatan v1.2.0](docs/RELEASE_NOTES_V1.2.0.md) · [Checklist penutupan](docs/IMPLEMENTATION_PLAN.md#penutupan-tahap-9)
- **Kandidat v1.2.0 `2e5832a`** · ZIP dengan SHA-256 `aa6206793e388679cbda83c59bc0acd98167aeb29d3483da083488510d3494df` lulus pemasangan baru dan upgrade resmi v1.1.1. Profil, key, port, Autostart, VPN utama, Exclude dan Restricted Public Access tetap tersimpan. Scheduled Reconnect Off. Bukti jaringan dan boot tetap memakai kandidat Tahap 9 `192c529`. [Artefak CI](https://github.com/milyarderpro/vpnku/actions/runs/51956719277/artifacts/17915855538) · [Bukti kandidat](docs/TESTING.md#kandidat-rilis-v120)
- **Review akhir lulus** · TL mereproduksi SHA-256 ZIP dari `2e5832a` dengan git archive di UTC. [Paket, pemasangan baru dan upgrade](https://github.com/milyarderpro/vpnku/actions/runs/51956719277) serta [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51956719253) lulus. Run kernel dan boot di SHA ini dibatalkan. Bukti `192c529` tetap berlaku karena hanya nomor versi berubah di runtime. Selisih ke `3c9c94c` hanya dokumentasi.


## Insiden reconnect

Pada 26 Desember 2026 pemilik melaporkan lima profil tambahan Blocked dengan link down, proxy Failed dan reconnect exhausted. Satu profil lain tetap sehat. Satu koneksi manual terverifikasi DNS OK dan pemilik melaporkan koneksi kembali online. Simulasi `2502049` mereproduksi batas empat percobaan dan penolakan startup pengganti saat stop gagal. Penyebab awal di VPS belum diketahui. Log timeout lama belum bisa dikaitkan dengan boot tertentu. Jangan mengulang gangguan pada perangkat pemilik.

## PC lokal · Simple Installer

Pemilik berhasil memasang v1.1.0 di Ubuntu 24.04.5 GNOME. Installer mula-mula menolak menimpa peluncur lama. Setelah backup konfigurasi dan pengarsipan program lama, SHA-256 dan validasi sudoers lulus. `vpn doctor` selesai, `vpn --version` sesuai dan `vpn list` masih menampilkan vpn01 serta vpn02 pada port 1081 dan 1082. Keduanya Offline seperti sebelumnya. Simpan backup. Pemilik sudah menguji seluruh kebutuhan PC lokal dan melaporkan semuanya berjalan tanpa kendala. Pekerjaan lokal selesai. Tidak perlu mengulang pengujian. Konfirmasi ini berlaku untuk penggunaan pemilik. Status akhir Main VPN, firewall dan recovery boot tidak dilaporkan secara terpisah. Target rilis tetap VPS XFCE.

Pemilik mengonfirmasi `vpn menu` kini berfungsi setelah penanganan Gum terpisah. Simple Installer v1.1.0 tidak memasang Gum dan `vpn doctor` tidak melaporkan kekurangannya. Untuk PC lokal pemilik tidak memerlukan koneksi otomatis setelah reboot. Autostart berbeda dari perlindungan saat boot.

## Posisi terakhir

- **8C.1 selesai.** [PR #21](https://github.com/milyarderpro/vpnku/pull/21) masuk main di `411eb6d`. Kandidat `b775d72394a0eb3f977f0fca3ab6a2c66cec4203` lulus review Cloud dan sudah diverifikasi masuk origin/main.
- [PR #22](https://github.com/milyarderpro/vpnku/pull/22) masuk main di `11ebca0`. Aturan handover berlaku lintas sesi.
- **8C.2 selesai dan masuk main di `15ba6f3`.** [PR #23](https://github.com/milyarderpro/vpnku/pull/23) di `codex/profile-actions` berbasis `11ebca0`. Kode `6c92037` tanpa temuan penghambat. Implementer melaporkan 277 tes lokal lulus termasuk tujuh Gum/PTY. [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51742192062) dan [integrasi Ubuntu terpisah](https://github.com/milyarderpro/vpnku/actions/runs/51742192693) lulus pada SHA kode. Setelah itu hanya catatan review. Boot dilewati.
- **8C.3 masuk main di `5600948`** melalui [PR #24](https://github.com/milyarderpro/vpnku/pull/24), branch `codex/import-key-flow`. TL memeriksa delta R1 di `7670449` dan menjalankan dua regresi Gum/PTY terkait. Keduanya lulus. Implementer melaporkan 291 tes lokal termasuk 11 Gum. [Ruff R1](https://github.com/milyarderpro/vpnku/actions/runs/51746466181) lulus pada SHA kode. [Integrasi Ubuntu](https://github.com/milyarderpro/vpnku/actions/runs/51745187610) di `9b468c7` tetap berlaku karena R1 hanya mengubah navigasi Gum, tes dan dokumen.
- **VPS diperbarui pemilik** dari `1d96e7b` ke `5600948` untuk 8C.1–3. Installer selesai. Status profil dan IP aktif tetap sama. [Ringkasan verifikasi](docs/ROADMAP_VPS.md).
- **Navigasi 8C diterima pemilik** · Menu di VPS terasa lebih sederhana, cepat dan nyaman. Login SSH baru setelah pembaruan belum dikonfirmasi terpisah. [PR dokumentasi #25](https://github.com/milyarderpro/vpnku/pull/25) masuk main di `43b6904`. Tidak perlu mengulang instalasi atau tes jaringan.

## Rilis stabil v1.1.0

- Pemilik menyetujui merge dan publikasi. [PR #26](https://github.com/milyarderpro/vpnku/pull/26) masuk main di `eddaf9e`. [Rilis v1.1.0](https://github.com/milyarderpro/vpnku/releases/tag/v1.1.0) terbit pada 25 Desember 2026. Tag cocok dengan hasil merge. [Pages](https://github.com/milyarderpro/vpnku/actions/runs/51765029592) lulus.
- ZIP terbit dari [kedua uji instalasi dan upgrade](https://github.com/milyarderpro/vpnku/actions/runs/51763442435) di `89bac44`. Seluruh 65 berkas cocok dengan tag. SHA-256 `ecc05208c765ad079d78cca98a3d2e3cd980d4818651b328f8b10226425fa866`. Digest ZIP dan checksum pendamping cocok dengan metadata GitHub sebelum publikasi.
- [Unduhan publik](https://github.com/milyarderpro/vpnku/actions/runs/51765217319) lulus di Ubuntu 24.04 tanpa login. Skrip Pages cocok dengan tag dan kedua aset cocok dengan digest. [PR #27](https://github.com/milyarderpro/vpnku/pull/27) mencatat bukti pascarilis. Pemilik sudah memasang paket stabil di VPS.

## Pembagian kerja

Pemilik mengirim prompt ke implementer di sesi lain. Technical Lead mengelola scope, keputusan, review, GitHub, dokumentasi dan panduan VPS. Jangan mengambil alih implementasi tanpa permintaan baru. Bahasa Indonesia santai dan singkat, UI dan log Inggris. Satu PR per subtahap, perbaikan pada PR yang sama. Commit, push, PR dan pemeriksaan CI rutin sudah diizinkan. Verifikasi SHA remote. Merge, force push, deploy dan perubahan jaringan nyata memerlukan izin tersendiri. Pakai kembali bukti yang berlaku.

## Rilis v1.1.1 · Gum pada instalasi

- [v1.1.1](https://github.com/milyarderpro/vpnku/releases/tag/v1.1.1) sudah terbit sebagai Latest dengan persetujuan pemilik. PR #28 dan #29 masuk main di `18c4d83` dan `1dc28c4`. Tag menunjuk ke `1dc28c4`. [Pages](https://github.com/milyarderpro/vpnku/actions/runs/51778462586) dan [verifikasi unduhan tanpa login](https://github.com/milyarderpro/vpnku/actions/runs/51785142253) lulus. Skrip Pages sesuai tag dan kedua aset cocok dengan digest.

- Review R1 selesai di `a8f7ed5`. [Uji paket](https://github.com/milyarderpro/vpnku/actions/runs/51777783826) dan [integrasi](https://github.com/milyarderpro/vpnku/actions/runs/51777783856) lulus. Boot dilewati dan eksekusi arm64 belum diuji.
- [Unggahan draf](https://github.com/milyarderpro/vpnku/actions/runs/51785030237) memakai artifact CI 17845411724 yang diverifikasi. Seluruh 66 berkas cocok dengan tag. Kedua digest aset GitHub cocok sebelum dan setelah publikasi. SHA-256 ZIP `f0ed1a25c84e4959d1d9da5e4e3c3c95e4628f5cb80bc769823d9986a2b7bbe5`.

- Branch `codex/installer-gum` mulai dari `15dadf1`. Kasus Gum v1.1.0 berasal dari catatan PC pemilik di PR #28. Reproduksi Cloud dan matriks Ubuntu terisolasi dicatat di panduan pengujian. [Bukti pengujian](docs/TESTING.md#gum-pada-instalasi-dan-pembaruan-v111)
- Installer dalam ZIP melayani Simple Installer dan `vpn update` dari bootstrap v1.1.0. Salinan privat Gum diverifikasi sebelum berkas aplikasi ditimpa. Menu dan doctor berbagi pemeriksaan versi. Kedua skenario installer lulus pada `4d4eb49`. [PR #29](https://github.com/milyarderpro/vpnku/pull/29) · [Checklist v1.1.1](docs/IMPLEMENTATION_PLAN.md#v111--gum-pada-instalasi-dan-pembaruan)
- R1 menyelaraskan workflow **Release candidate** dengan v1.1.1. Skenario `fresh` dan migrasi paket publik v1.0.0 memverifikasi Gum resmi dan ZIP kandidat di Ubuntu terisolasi. Workflow menerima tambahan hanya dari PR #29 pada branch `codex/installer-gum` di repo ini. Artifact bernama `vpn-manager-v1.1.1-candidate`. [Hasil pemeriksaan PR](https://github.com/milyarderpro/vpnku/pull/29/checks)

## Bukti 8C.1

- Label dan autostart biasa memperbarui metadata. Koneksi dan proxy memperbarui profil terkait. Refresh dan diagnosis kesehatan tetap lengkap. Pembaruan satu profil tidak memajukan waktu pemeriksaan global. Back/Esc serta daftar Diagnostics tanpa pemeriksaan jaringan tambahan.
- `fd90311` sempat ditahan karena endpoint atau key baru di port sama bisa tampil dengan IP lama. `b775d72` memeriksa identitas konfigurasi internal `health_config_id`. Jika berbeda, periksa ulang profil tersebut. Jika gagal, kosongkan IP lama dan tampilkan Unverified. CLI dan JSON publik tetap.
- Cloud TL melaporkan empat regresi lulus. Implementer melaporkan 268 tes Cloud lulus termasuk lima Gum. [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51734570887) dan [integrasi Ubuntu](https://github.com/milyarderpro/vpnku/actions/runs/51734602150) lulus pada kandidat tersebut. Lima tes Gum dilewati di CI. Boot dilewati.
- [Pengukuran Gum 0.17.0](https://github.com/milyarderpro/vpnku/blob/b775d72394a0eb3f977f0fca3ab6a2c66cec4203/docs/TESTING.md#navigasi-profil-tahap-8c1) di terminal simulasi dengan 6/10/25/50 profil. Median 10 profil dalam ms untuk simpan label 280 → 111, Back dari hasil Connect 248 → 58, buka profil 85 → 84, startup 430 → 467. Kelambatan umum VPS belum tereproduksi. Kapasitas tunnel nyata belum diukur.

## Cakupan 8C.2

[Checklist historis](docs/IMPLEMENTATION_PLAN.md#tahap-8--penyempurnaan-opsional) · [Panduan profil Gum](docs/GUM.md#profil-vpn) · [Bukti 8C.2](docs/TESTING.md#aksi-profil-tahap-8c2)

Aksi rutin memakai hasil pengukuran profil terkait atau pembacaan metadata. Ganti lokasi atau key memakai preview dengan token dan membaca ulang satu profil setelah Apply. Pesan gagal dan konfirmasi tindakan berisiko tetap tersedia. Bukti 8C.1 dipakai kembali untuk benchmark. Uji boot tidak diulang.

## Cakupan 8C.3

Review & Save menjadi satu layar dengan fokus awal Cancel. Profil dan key baru hanya disimpan saat Save atau Save & Connect. Rename pada pemilih key mengganti nama key tersimpan dan mengembalikan fokus untuk meneruskan impor. Esc kembali ke langkah asal. Jalur admin, kontrak CLI/JSON, dan aturan satu profil aktif per key memakai validasi yang sama.

## Revisi 8C.3 · R1

Pada Gum 0.17.0 di PTY dengan 15 file simulasi, `filter --strict --value=demo-file-8.conf` hanya menampilkan file 8. Panah bawah lalu Enter memilih file 8 lagi. Ctrl+U lalu panah bawah dan Enter memilih file 1. Regresi PTY gagal pada kondisi awal. Perbaikan di `Terminal.choose` menampilkan daftar penuh dengan fokus pada pilihan terakhir. Panah bawah lalu Enter kini memilih file 9. **Search…** membuka pencarian kosong dan dua kali Esc dari pencarian memulihkan daftar lengkap. Regresi terkait lulus. Backend dan alur penyimpanan memakai kode yang sudah diuji pada `9b468c7`.

## VPS

Ubuntu 24.04 XFCE, VPN utama dengan kill switch dan profil SOCKS5 localhost berport unik. Sasaran sekitar 10 aktif lalu puluhan tanpa batas aplikasi arbitrer. Saat v1.1.0, Main VPN verified, Protection active, Public Access Automatic. vpnmain, vpn01 dan vpn04 online dengan DNS OK tanpa IP duplikat. vpn02 dan vpn03 offline. Jangan menyalakan profil berdasarkan catatan historis ini. VPS pernah tidak terjangkau lewat SSH publik, Tailscale dan konsol provider lalu pulih. Penyebab belum diketahui.

Pertahankan sesi awal saat membuka SSH baru lewat Tailscale. Jangan reboot atau mengubah rute untuk tes. Pemilik menangani 1Browser.
