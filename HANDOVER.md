# VPNku · Serah terima Technical Lead

Baca [aturan proyek](AGENTS.md) dan [plan aktif](docs/IMPLEMENTATION_PLAN.md). Gunakan satu file ini lintas sesi lokal dan Cloud. Ganti status lama saat ada progres penting, keputusan, merge, deployment atau menjelang batas konteks. Tulis juga pekerjaan belum terkirim dan hambatan. Jangan menyalin rahasia, alamat pelanggan atau log mentah.

## Posisi terakhir

- **8C.1 siap merge setelah izin khusus pemilik.** [PR #21](https://github.com/milyarderpro/vpnku/pull/21) ke main terbuka, siap direview di GitHub, tanpa konflik saat dicek. Review teknis Cloud lulus tanpa temuan tersisa. Branch `codex/navigation-latency` di `b775d72394a0eb3f977f0fca3ab6a2c66cec4203`. Izin #20 tidak mencakup #21.
- Main lokal sudah disinkronkan ke [#20](https://github.com/milyarderpro/vpnku/pull/20) di `504d0c2` sebelum catatan ini. #20 hanya mengubah aturan agen. Tidak ada perubahan kode lokal tertunda. Prompt implementer 8C.2 siap di bawah. Belum dikirim ke implementer.
- **VPS terakhir dikonfirmasi di `1d96e7b`** setelah #18 dan #19. Spinner berfungsi, VPN busy tidak terlihat pada sesi terakhir. Semua menu Diagnostics pernah berhasil. Membuka profil, Back/Esc, Diagnostics dan Private keys terasa lambat. #21 belum dipasang. Usulan satu pembaruan setelah 8C.1–3 lulus review masih menunggu keputusan.
- Berikutnya cek status Git dan PR terkini. Bila sudah merged, verifikasi kandidat masuk origin/main. Jika masih terbuka dan pemilik menyetujui, gunakan merge commit dengan syarat SHA kepala sama, lalu verifikasi dan sinkronkan main secara fast-forward. Jika SHA berubah, periksa hanya delta dan CI terkait. Perbarui file ini. Mulai 8C.2 setelah #21 masuk main.

## Pembagian kerja

Pemilik mengirim prompt ke implementer di sesi lain. Technical Lead mengelola scope, keputusan, review, GitHub, dokumentasi dan panduan VPS. Jangan mengambil alih implementasi tanpa permintaan baru. Bahasa Indonesia santai dan singkat, UI dan log Inggris. Satu PR per subtahap, perbaikan pada PR yang sama. Commit, push, PR dan pemeriksaan CI rutin sudah diizinkan. Verifikasi SHA remote. Merge, force push, deploy dan perubahan jaringan nyata memerlukan izin tersendiri. Pakai kembali bukti yang berlaku.

## Bukti 8C.1

- Label dan autostart biasa memperbarui metadata. Koneksi dan proxy memperbarui profil terkait. Refresh dan diagnosis kesehatan tetap lengkap. Pembaruan satu profil tidak memajukan waktu pemeriksaan global. Back/Esc serta daftar Diagnostics tanpa pemeriksaan jaringan tambahan.
- `fd90311` sempat ditahan karena endpoint atau key baru di port sama bisa tampil dengan IP lama. `b775d72` memeriksa identitas konfigurasi internal `health_config_id`. Jika berbeda, periksa ulang profil tersebut. Jika gagal, kosongkan IP lama dan tampilkan Unverified. CLI dan JSON publik tetap.
- Cloud TL melaporkan empat regresi lulus. Implementer melaporkan 268 tes Cloud lulus termasuk lima Gum. [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51734570887) dan [integrasi Ubuntu](https://github.com/milyarderpro/vpnku/actions/runs/51734602150) lulus pada kandidat tersebut. Lima tes Gum dilewati di CI. Boot dilewati.
- [Pengukuran Gum 0.17.0](https://github.com/milyarderpro/vpnku/blob/b775d72394a0eb3f977f0fca3ab6a2c66cec4203/docs/TESTING.md#navigasi-profil-tahap-8c1) di terminal simulasi dengan 6/10/25/50 profil. Median 10 profil dalam ms untuk simpan label 280 → 111, Back dari hasil Connect 248 → 58, buka profil 85 → 84, startup 430 → 467. Kelambatan umum VPS belum tereproduksi. Kapasitas tunnel nyata belum diukur.

## Prompt siap salin · 8C.2

```text
Kamu implementer milyarderpro/vpnku. Kerjakan hanya 8C.2 setelah memastikan origin/main sudah memuat PR #21. Baca AGENTS.md, HANDOVER.md, plan aktif, PRD F13–F14 dan GUM terkait. Cek Git, pertahankan pekerjaan pengguna, lanjutkan branch dan PR terkait jika ada. Jika belum, gunakan codex/profile-actions dari origin/main dan satu draft PR. Lengkapi checklist sebelum coding.

Target Gum untuk profil biasa, misalnya vpn01 → Disconnect → langsung halaman vpn01 Offline. Connect, Disconnect, Restart, Start/Stop proxy dan Enable/Disable autostart yang jelas cukup satu pilihan. Tunjukkan dampak putus sesi secara singkat sebelum dipilih. Jika autostart ambigu, tetap minta pilihan eksplisit. Edit label cukup input. Ganti lokasi/key offline cukup satu Apply setelah memilih. Pertahankan preview, validasi token dan konfirmasi penggantian online.

Tampilkan sukses rutin di halaman yang sama hingga navigasi berikut, tanpa Back wajib atau jeda buatan. Jaga fokus agar Enter berulang tidak memicu aksi kebalikan. Pertahankan pesan gagal, peringatan dan laporan penting. Pertahankan konfirmasi Main VPN, Recover profile meski memakai down, hapus profil/key, Public Access, Exclude dan perubahan perlindungan.

Jaga spinner 300 ms, batas tunggu lock, satu eksekusi tulis, validasi backend terkini, rollback, kerahasiaan key, CLI/JSON dan performa 8C.1. Uji alur dan fokus Gum/PTY, gagal sebagian, Unverified, aksi berisiko dan jumlah panggilan backend. Jangan ulang benchmark atau CI lama yang masih sah. Jalankan tes terarah, suite unit sekali di akhir, Ruff lint dan format, git diff --check serta CI terdampak sesuai AGENTS.md. Tanpa perubahan VPS, jaringan aktif atau 1Browser.

Sinkronkan checklist, panduan dan HANDOVER.md. Periksa diff dan rahasia. Commit, push dan verifikasi SHA remote, buka atau perbarui PR. Laporkan PR, SHA, bukti tes/CI sesuai kandidat, hal yang dilewati dan risiko tersisa. Berhenti di review Technical Lead. Jangan merge, deploy atau mulai 8C.3.
```

## Keputusan berikutnya · 8C.3

Gabungkan dua tinjauan impor menjadi Review & Save dengan Save, Save & Connect, Edit settings dan Cancel. Jaga nama/port otomatis, validasi, konfigurasi dengan atau tanpa key dan deteksi duplikat. Satu key klien hanya boleh aktif pada satu profil. Bila simpan berhasil tetapi koneksi gagal, jelaskan tanpa impor ulang. Add/Rename kembali ke konteks asal termasuk impor. Delete tetap dikonfirmasi. Esc naik satu tingkat dan posisi pilihan dipertahankan.

## VPS

Ubuntu 24.04 XFCE, VPN utama dengan kill switch dan profil SOCKS5 localhost berport unik. Sasaran sekitar 10 aktif lalu puluhan tanpa batas aplikasi arbitrer. Catatan lama menunjukkan vpnmain dan vpn01–04 online, vpn05 offline, port 1081–1085. VPS pernah tidak terjangkau lewat SSH publik, Tailscale dan konsol provider lalu pulih. Penyebab belum diketahui.

Sebelum deployment yang disetujui, cek SHA, Git bersih, akses cadangan, konfigurasi dan pemulihan. Pertahankan SSH, Tailscale, XRDP, kill switch, profil, key dan port. Setelah pemasangan, cek status, DNS, IP, proxy dan akses admin. Minta pemilik mengamati waktu Enter hingga kursor siap untuk profil pertama dan ulang, Back/Esc, Diagnostics dan Private keys. Jangan reboot atau mengubah rute untuk tes. Pemilik menangani 1Browser.
