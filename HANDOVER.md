# VPNku · Serah terima Technical Lead

Baca [aturan proyek](AGENTS.md) dan [plan aktif](docs/IMPLEMENTATION_PLAN.md). Gunakan satu file ini lintas sesi lokal dan Cloud. Ganti status lama saat ada progres penting, keputusan, merge, deployment atau menjelang batas konteks. Tulis juga pekerjaan belum terkirim dan hambatan. Jangan menyalin rahasia, alamat pelanggan atau log mentah.

## Posisi terakhir

- **8C.1 selesai.** [PR #21](https://github.com/milyarderpro/vpnku/pull/21) masuk main di `411eb6d`. Kandidat `b775d72394a0eb3f977f0fca3ab6a2c66cec4203` lulus review Cloud dan sudah diverifikasi masuk origin/main.
- [PR #22](https://github.com/milyarderpro/vpnku/pull/22) menyatukan handover dan aturan pembaruan di AGENTS.md. Gunakan versi file ini di main setelah merge. Pemilik menyetujui merge #21 dan #22 saja.
- **Kandidat 8C.2 siap untuk review Technical Lead** di `codex/profile-actions` dari origin/main `11ebca0`. Gum menampilkan aksi langsung dan hasil rutin di profil biasa. Fokus awal ada di View details. Recover tetap meminta konfirmasi dan admin menolak jika keadaan pemulihan sudah berubah. Tes lokal lulus. Gunakan draft PR dan pemeriksaan CI pada SHA kandidat untuk review.
- **VPS terakhir dikonfirmasi di `1d96e7b`** setelah #18 dan #19. Spinner berfungsi, VPN busy tidak terlihat pada sesi terakhir. Semua menu Diagnostics pernah berhasil. Membuka profil, Back/Esc, Diagnostics dan Private keys terasa lambat. 8C.1 belum dipasang. Rencanakan satu pembaruan VPS setelah 8C.1–3 lulus review. Minta izin tersendiri sebelum deployment.

## Pembagian kerja

Pemilik mengirim prompt ke implementer di sesi lain. Technical Lead mengelola scope, keputusan, review, GitHub, dokumentasi dan panduan VPS. Jangan mengambil alih implementasi tanpa permintaan baru. Bahasa Indonesia santai dan singkat, UI dan log Inggris. Satu PR per subtahap, perbaikan pada PR yang sama. Commit, push, PR dan pemeriksaan CI rutin sudah diizinkan. Verifikasi SHA remote. Merge, force push, deploy dan perubahan jaringan nyata memerlukan izin tersendiri. Pakai kembali bukti yang berlaku.

## Bukti 8C.1

- Label dan autostart biasa memperbarui metadata. Koneksi dan proxy memperbarui profil terkait. Refresh dan diagnosis kesehatan tetap lengkap. Pembaruan satu profil tidak memajukan waktu pemeriksaan global. Back/Esc serta daftar Diagnostics tanpa pemeriksaan jaringan tambahan.
- `fd90311` sempat ditahan karena endpoint atau key baru di port sama bisa tampil dengan IP lama. `b775d72` memeriksa identitas konfigurasi internal `health_config_id`. Jika berbeda, periksa ulang profil tersebut. Jika gagal, kosongkan IP lama dan tampilkan Unverified. CLI dan JSON publik tetap.
- Cloud TL melaporkan empat regresi lulus. Implementer melaporkan 268 tes Cloud lulus termasuk lima Gum. [Ruff](https://github.com/milyarderpro/vpnku/actions/runs/51734570887) dan [integrasi Ubuntu](https://github.com/milyarderpro/vpnku/actions/runs/51734602150) lulus pada kandidat tersebut. Lima tes Gum dilewati di CI. Boot dilewati.
- [Pengukuran Gum 0.17.0](https://github.com/milyarderpro/vpnku/blob/b775d72394a0eb3f977f0fca3ab6a2c66cec4203/docs/TESTING.md#navigasi-profil-tahap-8c1) di terminal simulasi dengan 6/10/25/50 profil. Median 10 profil dalam ms untuk simpan label 280 → 111, Back dari hasil Connect 248 → 58, buka profil 85 → 84, startup 430 → 467. Kelambatan umum VPS belum tereproduksi. Kapasitas tunnel nyata belum diukur.

## Cakupan 8C.2

[Checklist aktif](docs/IMPLEMENTATION_PLAN.md#tahap-8--penyempurnaan-opsional) · [Panduan profil Gum](docs/GUM.md#profil-vpn) · [Bukti 8C.2](docs/TESTING.md#aksi-profil-tahap-8c2)

Aksi rutin memakai hasil pengukuran profil terkait atau pembacaan metadata. Ganti lokasi atau key memakai preview dengan token dan membaca ulang satu profil setelah Apply. Pesan gagal dan konfirmasi tindakan berisiko tetap tersedia. Bukti 8C.1 dipakai kembali untuk benchmark. Boot dan verifikasi VPS menunggu cakupan rilis serta izin terpisah.

## Keputusan berikutnya · 8C.3

Gabungkan dua tinjauan impor menjadi Review & Save dengan Save, Save & Connect, Edit settings dan Cancel. Jaga nama/port otomatis, validasi, konfigurasi dengan atau tanpa key dan deteksi duplikat. Satu key klien hanya boleh aktif pada satu profil. Bila simpan berhasil tetapi koneksi gagal, jelaskan tanpa impor ulang. Add/Rename kembali ke konteks asal termasuk impor. Delete tetap dikonfirmasi. Esc naik satu tingkat dan posisi pilihan dipertahankan.

## VPS

Ubuntu 24.04 XFCE, VPN utama dengan kill switch dan profil SOCKS5 localhost berport unik. Sasaran sekitar 10 aktif lalu puluhan tanpa batas aplikasi arbitrer. Catatan lama menunjukkan vpnmain dan vpn01–04 online, vpn05 offline, port 1081–1085. VPS pernah tidak terjangkau lewat SSH publik, Tailscale dan konsol provider lalu pulih. Penyebab belum diketahui.

Sebelum deployment yang disetujui, cek SHA, Git bersih, akses cadangan, konfigurasi dan pemulihan. Pertahankan SSH, Tailscale, XRDP, kill switch, profil, key dan port. Setelah pemasangan, cek status, DNS, IP, proxy dan akses admin. Minta pemilik mengamati waktu Enter hingga kursor siap untuk profil pertama dan ulang, Back/Esc, Diagnostics dan Private keys. Jangan reboot atau mengubah rute untuk tes. Pemilik menangani 1Browser.
