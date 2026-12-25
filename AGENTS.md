# Aturan implementer VPN Manager

Gunakan bahasa Indonesia sehari-hari untuk percakapan dan panduan. Gunakan bahasa Inggris singkat untuk kode, tampilan terminal dan log teknis.

**Target rilis tunggal** · VPS Ubuntu 24.04 dengan XFCE. PC lokal hanya untuk pengembangan. Gunakan topologi jaringan, jalur admin dan sesi grafis VPS target sebagai acuan. Jangan mensyaratkan rilis PC atau mengasumsikan gateway privat, NetworkManager maupun Wayland.

## Cara kerja hemat waktu

Baca [HANDOVER.md](HANDOVER.md) saat mengambil alih. Perbarui file yang sama setiap ada progres penting, merge PR, deployment, perubahan keputusan dan sebelum konteks atau token menipis. Catat bukti yang masih berlaku, pekerjaan belum terkirim, hambatan dan langkah berikutnya tanpa rahasia.

1. Periksa status Git. Pertahankan pekerjaan pengguna. Ikuti instruksi terbaru pengguna, lalu bagian aktif [plan](docs/IMPLEMENTATION_PLAN.md), ID terkait di [PRD](docs/PRD.md) dan modul yang terdampak. Baca [README](README.md) bila perlu memeriksa struktur. Buka audit lama hanya untuk masalah yang terkait.
2. Jika diminta melanjutkan tanpa cakupan khusus, kerjakan satu subtahap teknis berikutnya sampai selesai. Jangan mengambil pengujian pengguna sebagai tugas AI. Jika pengguna meminta beberapa tahap, ikuti cakupan tersebut.
3. Langsung implementasikan dan uji. Hindari rencana kedua, prompt panjang, fitur tambahan, refaktor di luar tugas dan audit ulang menyeluruh. Lanjutkan pekerjaan independen bila satu uji nyata terhalang.
4. Centang hanya yang terbukti. Catat hasil singkat di plan atau tautkan bukti di [TESTING.md](docs/TESTING.md) tanpa menduplikasi. Perbarui panduan bila cara pakai berubah, README bila struktur berubah dan PRD bila keputusan produk berubah.
5. Periksa diff, berkas baru dan rahasia. Kelompokkan perubahan yang sudah diuji dalam satu commit lokal per subtahap implementasi, kecuali diminta lain. Setelah setiap commit, langsung push ke branch kerja yang sama di GitHub dan pastikan commit terbaru sudah tersimpan agar sesi lain bisa melanjutkan, kecuali pengguna meminta sebaliknya. Jika push gagal, laporkan branch dan commit yang belum terkirim. Jangan force push atau merge PR tanpa persetujuan khusus. Laporkan hasil, tes, sisa risiko dan tindakan pengguna bila diperlukan. Hindari daftar panjang dan log mentah.

## Kapan pekerjaan selesai

- Pengguna sudah memberi izin untuk membuat dan memperbarui PR di repo ini. Setelah push, langsung buka PR ke `main` atau perbarui PR yang sudah ada tanpa meminta konfirmasi atau menunggu balasan pengguna, kecuali pengguna menginstruksikan lain. Lanjutkan pemeriksaan CI dan laporkan tautan PR beserta hasilnya.
- Gunakan satu PR per tahap. Perbaikan, tes dan dokumentasi tetap di branch yang sama. Izin ini tidak mencakup merge, force push atau deploy.
- Sebelum menulis kode, ambil kriteria selesai dari plan dan PRD. Jika ada yang kurang, lengkapi di checklist yang sama. Tolak konfigurasi yang belum didukung secara aman tanpa mengubah sistem pengguna.
- Setelah review utama, periksa hanya temuan dan regresi yang berkaitan langsung. Gunakan kembali bukti yang masih berlaku. Untuk perubahan kode, cocokkan hasil CI dengan kandidat yang diperiksa.
- Tahan merge jika ada bukti risiko keamanan, kehilangan akses atau data, kegagalan fungsi inti, atau bukti wajib untuk cakupan perubahan belum tersedia. Catat penyempurnaan lain di backlog. Pisahkan keputusan merge dari kesiapan rilis dan aktivasi VPS sesuai PRD.

## Batas pengujian dan pemasangan

- PC kerja dan VPS aktif bukan mesin uji. AI tidak boleh reboot, shutdown, memutus koneksi aktif atau mengubah boot, rute, DNS maupun firewall di sana untuk pengujian. Jangan meminta pengguna melakukan hal tersebut sebagai jalan pintas.
- Gunakan GitHub Actions untuk installer, kernel dan pengujian sistem terisolasi. Uji boot dan perubahan berdampak luas hanya di VM uji terpisah yang disetujui pengguna. Jangan membuat VM atau Docker lokal untuk tes. Jika belum tersedia, tandai tertunda dan lanjutkan pekerjaan terisolasi. Ulangi uji boot hanya bila perubahan atau kegagalan memengaruhi buktinya. AI tidak memulai reboot perangkat pengguna.
- Instalasi dan pembaruan tidak boleh mengaktifkan layanan boot baru, VPN utama atau Direct secara otomatis. Pisahkan aktivasi dari instalasi. Perubahan jaringan nyata membutuhkan persetujuan spesifik pengguna, pratinjau dampak dan pemulihan yang sudah terbukti.

## Pembagian tugas

- **AI** menguji CLI, JSON, WireGuard, DNS, SOCKS5 dan isolasi melalui tes teknis. Berikan alamat proxy lengkap dan hasil pemeriksaan secukupnya.
- **Pengguna** menangani seluruh pengujian 1Browser di PC dan VPS. AI tidak boleh membuka, menjalankan, mengotomasi, membaca data atau mengubah konfigurasi 1Browser. Jangan meminta hasil browser untuk melanjutkan pekerjaan teknis yang tidak bergantung padanya.
- Bedakan kode selesai, terpasang, dan terverifikasi di mesin nyata. Jangan menganggap simulasi sebagai bukti nyata. Gunakan bukti yang sudah tersedia. Jika akses admin dibatasi, berikan satu langkah terminal yang diperlukan dan minta hanya hasil yang relevan.

## Kode

- CLI membaca pilihan serta menampilkan hasil. Gunakan ulang logika di `services/`. Tindakan Ubuntu ada di `linux/` tanpa impor UI. Simpan pengaturan melalui `config.py`, validasi izin di sisi admin. Bash untuk instalasi dan pencopotan. Pertahankan satu paket untuk pengembangan dan rilis VPS.
- Ikuti PEP 8, empat spasi, impor eksplisit dan tipe pada fungsi publik. Satu fungsi punya satu tujuan. Pisahkan keputusan dari efek samping. Komentar menjelaskan alasan yang sulit terlihat. Jangan menjalankan operasi sistem saat impor.
- Nama modul, fungsi dan variabel memakai `snake_case`, kelas `PascalCase`, konstanta `UPPER_SNAKE_CASE`. Contoh yang jelas adalah `validate_profile_name`, `is_ready`, `timeout_seconds` dan `test_import_rejects_duplicate_port`. Hindari nama samar, berkas serbaguna dan salinan kode berversi.
- Gunakan modul yang ada sebelum menambah dependensi atau lapisan baru. Hindari duplikasi, nilai khusus mesin dan kerangka kosong. Tangani kegagalan secara eksplisit. Pertahankan CLI ringkas, detail opsional, JSON versi 1 satu objek tanpa dialog, dan kode keluar 0–4.

## Keamanan dan tes

- Jalankan program melalui `linux/commands.py` dengan daftar argumen dan batas waktu. Batasi tindakan admin. Aplikasi tetap berjalan sebagai pengguna asal. Jangan jalankan hook impor atau beri agen sudo bebas. Jaga kunci dan data pribadi dari log, JSON, argumen dan Git.
- Validasi sebelum mengubah keadaan, kunci transaksi dan simpan secara atomik. Pastikan operasi aman diulang. Bersihkan hanya milik aplikasi. Jangan membuka jalur cadangan saat perlindungan gagal.
- Tes biasa tanpa root, internet, kunci asli atau perubahan jaringan. Pakai lingkungan terisolasi untuk tes jaringan dan bersihkan setelah selesai. Jangan memutus profil aktif, reboot, memasang ulang atau mengubah rute mesin pengguna untuk tes tanpa persetujuan. Buktikan pemulihan independen sebelum mengubah rute utama. Di VPS verifikasi akses cadangan dan login baru.
- Untuk bug, buktikan kegagalan lalu tambahkan tes regresi. Untuk fitur, uji jalur berhasil dan gagal yang berdampak. Jalankan tes terkait selama bekerja. Jalankan suite unit satu kali pada akhir perubahan kode dan integrasi yang terdampak. Untuk jaringan, uji juga kondisi putus, pemulihan dan profil sebelah. Sebelum rilis jalankan seluruh tes relevan. Jangan mengulang tes yang sama tanpa perubahan atau alasan baru.
- Untuk perubahan dokumen saja, periksa tautan, konsistensi dan `git diff --check`. Jangan menjalankan tes jaringan. Jangan menghapus pengujian keamanan demi mempercepat rilis.
