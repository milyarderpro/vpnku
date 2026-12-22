# Audit Tahap 1 · 22 Desember 2026

Versi yang diperiksa adalah `018b167` di Ubuntu 24.04. Cakupan meliputi kode, hasil pengguna, log systemd dan tes terisolasi. Tidak ada perubahan pada kode aplikasi, konfigurasi host, sesi 1Browser atau layanan aktif.

**Keputusan** · Dua proxy sudah bisa dipakai untuk uji browser. Selesaikan A1–A4 dan ulangi uji layanan sebelum menutup Tahap 1. Selesaikan A5 sebelum memakai status untuk menilai jalur utama. Perubahan IP setelah reconnect diterima untuk MVP.

## Temuan dan syarat perbaikan

### A1 · Tinggi · Pengaturan lama bisa hilang saat penggantian gagal dua kali

Di [connections.py baris 74–94](../src/vpn_manager/services/connections.py#L74), konfigurasi baru ditulis sebelum diverifikasi. Saat verifikasi gagal, penghentian kedua dilakukan sebelum berkas lama ditulis kembali. Jika penghentian itu juga gagal, program memberi peringatan, tetapi salinan lama hanya ada di memori proses.

Uji dengan penyimpanan sementara, konfigurasi tiruan, hasil verifikasi gagal dan penghentian kedua yang melempar kesalahan. Setelah operasi, berkas masih berisi konfigurasi pengganti. Tidak ada bukti kejadian ini menimpa profil pengguna.

Simpan salinan terakhir yang baik secara aman sampai perubahan sukses. Pisahkan pemulihan berkas dari penghentian layanan. Bila proses belum berhenti, laporkan kondisi sebenarnya dan hindari menyalakan dua konfigurasi. Uji bahwa profil lama bisa dipulihkan setelah proses berakhir, dengan nama dan port yang sama.

### A2 · Tinggi · Penghentian proxy menunggu sesi yang masih terbuka

Log unit proxy vpn01 sekitar 14.42 WIB menunjukkan waktu tunggu habis dan SIGKILL. Unit SOCKS di dalam ruang jaringan berhenti dengan sukses. Kedua unit berjalan kembali setelah pengguna menyambungkan profil.

Di [socks.py baris 65–122](../src/vpn_manager/linux/socks.py#L65), pembatalan tugas utama tidak membatalkan semua tugas penerusan yang masih aktif sebelum menunggu penutupan server. Pada Python 3.12, uji lokal dengan satu koneksi terbuka dan socket Unix tiruan menunjukkan tugas masih hidup setelah 5,2 detik. Setelah kedua ujung ditutup, tugas selesai. Batas systemd adalah 5 detik.

[Tes integrasi baris 100–107](../tests/integration/kernel_isolation.py#L100) mengizinkan penghentian paksa setelah 3 detik. Ini menjelaskan mengapa tes penutupan sesi bisa lulus meski proses macet. Filter [vpn logs](../src/vpn_manager/linux/systemd.py#L28) juga tidak menampilkan kegagalan timeout dari systemd.

Hentikan penerimaan sesi, batalkan tugas penerusan dan tutup kedua ujung dengan batas waktu. Bedakan pembersihan darurat tes dari hasil tes sebenarnya. Uji tanpa sesi, dengan sesi diam dan sesi aktif. Proses harus keluar normal sebelum 5 detik, unit menjadi inactive, profil lain tetap aktif dan port dapat dipakai ulang. Tampilkan penyebab kegagalan yang sudah disaring, tanpa log mentah.

### A3 · Sedang · Pemeriksaan duplikat mengembalikan kode sukses saat IP belum diketahui

[admin.py baris 43–47](../src/vpn_manager/admin.py#L43) hanya memeriksa duplikat yang ditemukan. Dengan simulasi satu profil aktif tanpa IP, hasil memuat `uniqueness=unknown` dan `ready=false`, tetapi kode keluar 0. Otomatisasi yang hanya membaca kode keluar dapat salah melanjutkan tugas.

Uji tiga keadaan dengan profil aktif. IP terverifikasi dan berbeda harus menghasilkan 0, IP sama atau belum diketahui harus menghasilkan 1. Profil yang sengaja dimatikan tidak boleh menggagalkan profil aktif. Pertahankan perilaku status biasa. Selama menunggu perbaikan, gunakan `vpn ready NAMA --unique --json` dan periksa `ready` untuk setiap profil.

### A4 · Sedang · Tes unit membaca direktori mesin

[Tes penggantian profil](../tests/unit/test_profiles.py#L70) memakai penyimpanan profil sementara tetapi tetap memeriksa berkas permintaan proxy di /run/vpn-manager/. Setelah pemasangan, pengguna biasa mendapat PermissionError. Arahkan direktori status ke folder sementara dalam tes dan uji kondisi proxy diminta maupun tidak. Tes standar harus lulus tanpa sudo setelah aplikasi terpasang. Jangan melonggarkan izin direktori sistem.

### A5 · Sedang · Status jalur host belum diukur

[admin.py baris 45](../src/vpn_manager/admin.py#L45) selalu menampilkan jaringan bawaan. Itu menggambarkan rancangan Tahap 1. Nilai ini tidak membuktikan IP publik host tetap sama. Beri label sebagai mode konfigurasi dan pisahkan dari pemeriksaan jalur aktual. Saat bukti belum tersedia, tampilkan belum diperiksa.

## Bukti dan batas pengujian

| Pemeriksaan | Hasil |
|---|---|
| Tes unit standar sesuai [panduan](TESTING.md) | 16 lulus, 1 kesalahan izin pada A4 |
| Tes unit dengan direktori status sementara khusus audit | 17 dari 17 lulus. Perubahan hanya berlaku di proses tes. |
| check-installer.sh | Lulus dua pemasangan terisolasi, izin, aturan sudo, unit dan perbandingan jaringan. Pemanggilan daemon-reload ditiru. |
| run-isolated.sh | Lulus untuk dua tunnel kernel, DNS, IP dari layanan uji lokal, isolasi antarprofil, IPv6, UDP dan loopback. Batas penghentian dijelaskan di A2. |
| Pemeriksaan PC tanpa memutus koneksi | Kedua unit proxy aktif dan hanya mendengarkan pada 127.0.0.1 port 1081 dan 1082 saat diperiksa. |
| Bukti pengguna | IP dua browser cocok dengan masing-masing proxy dan berbeda. Pemutusan vpn01 sesuai harapan, sambung ulang berhasil di port 1081 dengan IP baru. |

Pemisahan CLI, logika fitur dan operasi Linux sudah jelas. Pertahankan pemisahan ini, penulisan berkas atomik dan pemeriksaan rute per profil. Penulisan atomik satu berkas belum menjamin pemulihan seluruh rangkaian penggantian profil.

Belum dibuktikan di mesin nyata dalam audit ini adalah ketahanan setelah terminal ditutup atau reboot, perbandingan IP host sebelum dan sesudah, akses port dari perangkat lain, penghentian terpisah proxy dan tunnel dari sisi browser, serta DNS, WebRTC, IPv6 dan UDP/QUIC browser. Pengujian 1Browser tetap dilakukan pengguna. Lihat [checklist](IMPLEMENTATION_PLAN.md#pengujian-manual-1browser-oleh-pengguna).
