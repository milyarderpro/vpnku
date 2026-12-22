# Panduan implementer VPN Manager

Berlaku untuk seluruh repositori. Gunakan bahasa Indonesia sehari-hari yang mudah dipahami pengguna nonteknis saat mengobrol, menjelaskan hasil, dan menulis panduan pengguna. Pertahankan nama perintah, jalur berkas, dan istilah teknis yang perlu dicocokkan dengan kode.

## 1. Sebelum mengubah kode

1. Baca [README.md](README.md) untuk struktur, [PRD.md](docs/PRD.md) untuk perilaku produk, dan bagian terkait di [IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) untuk urutan serta syarat lulus.
2. Periksa perubahan lokal dan kode yang sudah ada. Pertahankan pekerjaan pengguna. Jangan merapikan berkas yang tidak terkait dengan tugas.
3. Tentukan tahap, ID kebutuhan dan contoh hasil yang bisa diuji. Jika diminta melanjutkan tanpa tahap khusus, ambil pekerjaan pertama yang belum selesai dan prasyaratnya sudah terpenuhi.
4. Kerjakan satu perubahan yang bisa diperiksa sampai tuntas. Buat modul saat dibutuhkan. Hindari kerangka kosong, fitur yang ditunda dan dependensi baru tanpa kebutuhan nyata.
5. Jika dokumen berbeda, gunakan PRD untuk perilaku, README untuk lokasi kode dan rencana untuk urutan kerja. Ikuti keputusan terbaru pengguna. Sampaikan bila ada konflik yang memengaruhi keamanan atau hasil yang akan diterima pengguna.

## 2. Tempatkan kode sesuai tugasnya

| Lokasi | Tanggung jawab |
|---|---|
| `cli.py`, `menu.py` | Baca pilihan dan tampilkan hasil. Panggil operasi yang sama dari kedua antarmuka. |
| `admin.py` | Periksa identitas, izin tindakan dan profil di sisi yang memiliki hak admin. |
| `config.py` | Baca, validasi dan simpan pengaturan. Pusatkan nilai bawaan di satu tempat. |
| `services/` | Putuskan perilaku fitur, urutan tindakan dan penanganan kegagalan. Kembalikan hasil terstruktur tanpa mencetak tampilan. |
| `linux/` | Jalankan tindakan khusus Ubuntu. Jangan mengimpor menu, CLI atau layanan fitur dari sini. |
| `scripts/`, `systemd/` | Instalasi, pencopotan dan definisi layanan. Panggil logika Python yang sama. |
| `tests/` | Pisahkan tes logika, tes integrasi dan data tiruan sesuai README. |

Contoh saat menambah aturan IP duplikat, tulis keputusan di `services/health.py`. Menu, CLI dan agen membaca hasil yang sama. Jangan menghitung ulang duplikat di setiap antarmuka.

Gunakan satu paket untuk PC dan VPS. Bedakan kemampuan mesin melalui pemeriksaan dan konfigurasi. Jangan membuat salinan kode khusus mesin atau menanam nama pengguna, lokasi proyek, port contoh dan nama profil contoh di logika aplikasi.

## 3. Penamaan yang jelas

Gunakan bahasa Inggris yang konsisten untuk nama kode. Ikuti kosakata PRD dan periksa istilah yang sudah dipakai sebelum membuat nama baru.

| Jenis | Gunakan | Hindari |
|---|---|---|
| Modul Python | `profiles.py`, `routing.py` | `misc.py`, `utils2.py`, `final_fix.py` |
| Fungsi dengan kata kerja | `validate_profile_name()`, `stop_proxy()` | `process()`, `do_it()` |
| Variabel sesuai isinya | `profile_name`, `proxy_port` | `data1`, `p`, `tmp2` |
| Kondisi benar atau salah | `is_connected`, `has_duplicate_ip` | `flag`, `status2` |
| Nilai dengan satuan | `timeout_seconds`, `retry_delay_ms` | `time1`, `delay` tanpa satuan yang jelas |
| Kelas dan kesalahan | `ProfileConfig`, `ProxyPortInUseError` | `Manager2`, `MyError` |
| Konstanta | `DEFAULT_PROXY_PORT` | Angka yang sama tersebar di banyak fungsi |
| Tes perilaku | `test_import_rejects_duplicate_port` | `test_import_2` |

- Pakai `snake_case` untuk modul, fungsi dan variabel, `PascalCase` untuk kelas, serta `UPPER_SNAKE_CASE` untuk konstanta. Singkatan umum seperti IP, DNS dan VPN boleh dipakai.
- Bedakan konsep yang berbeda. `is_connected` berarti koneksi tersambung. `is_ready` berarti seluruh syarat pekerjaan terpenuhi. Jangan menjadikan keduanya sinonim.
- Hindari versi berkas seperti `proxy_new.py` dan `proxy_old.py`. Simpan riwayat perubahan melalui Git.

## 4. Tulis kode yang mudah ditelusuri

- Ikuti PEP 8, empat spasi per tingkat, dan konfigurasi format di `pyproject.toml` saat tersedia. Gunakan impor eksplisit. Jangan memformat ulang seluruh proyek untuk perubahan kecil.
- Beri anotasi tipe pada parameter dan hasil fungsi publik. Gunakan tipe data sederhana. Buat kelas bila ada data atau perilaku yang memang perlu dikelompokkan.
- Beri setiap fungsi satu tujuan yang bisa dijelaskan singkat. Periksa masukan dan kondisi gagal di awal. Pisahkan bagian yang memiliki aturan, efek samping atau kebutuhan tes sendiri.
- Pisahkan keputusan dari tindakan sistem agar aturan bisa diuji tanpa akses admin. Mengimpor modul tidak boleh menjalankan perintah, membuka koneksi atau menulis berkas.
- Jelaskan alasan keputusan yang tidak terlihat dari kode, terutama urutan firewall dan pemulihan. Tulis docstring untuk kontrak yang perlu menjelaskan efek samping, izin atau kegagalan. Hindari komentar yang sekadar mengulang baris kode.
- Gunakan pustaka standar bila sudah mencukupi. Tambahkan dependensi hanya jika manfaatnya jelas, lalu catat cara memasang dan mengujinya. Hindari lapisan tambahan untuk kebutuhan yang belum ada.
- Tangkap kesalahan yang bisa ditangani. Jangan memakai `except: pass` atau mengembalikan sukses saat operasi gagal. Pesan harus menjelaskan tindakan yang gagal, dampak dan langkah perbaikan tanpa membocorkan rahasia.
- Pertahankan kontrak perintah, kode keluar dan JSON sesuai PRD. Dalam mode `--json`, keluarkan satu objek ke stdout termasuk saat gagal. Jangan tampilkan dialog, warna atau log di stdout.

## 5. Lindungi jaringan dan data pengguna

- Jalankan program sistem lewat `linux/commands.py` dengan daftar argumen, batas waktu dan pemeriksaan hasil. Jangan menyisipkan input ke perintah shell atau mengeksekusi instruksi dari berkas impor.
- Batasi hak admin pada operasi yang diizinkan. Jalankan aplikasi pengguna dengan identitas pengguna asal. Jangan memberikan akses sudo bebas kepada agen.
- Jangan simpan kunci asli, konfigurasi VPN pengguna, log mentah atau data pemulihan di repositori. Gunakan data tiruan untuk tes. Periksa juga pesan kesalahan dan argumen proses agar bebas rahasia.
- Validasi sebelum mengubah keadaan. Kunci perubahan bersamaan, simpan konfigurasi secara atomik dan pastikan operasi aman diulang. Bila gagal di tengah proses, bersihkan hanya sumber daya milik operasi tersebut.
- Saat jalur terlindungi gagal, pertahankan blokir. Jangan beralih ke IP asli atau VPN lain tanpa aturan yang mengizinkan. Jangan menonaktifkan perlindungan agar tes lulus.
- Jangan mengubah jaringan aktif hanya untuk menguji kode. Gunakan lingkungan uji yang disiapkan. Sebelum mengubah jalur utama, pastikan pemulihan independen sudah diuji. Di VPS, pastikan ada akses pemulihan dan uji login baru sebelum konfirmasi.

## 6. Uji dan tutup pekerjaan

- Untuk perilaku baru, uji jalur berhasil dan kegagalan yang relevan. Saat memperbaiki bug, buat tes yang menunjukkan masalah lalu pastikan tes lulus setelah perbaikan.
- Tes unit harus bisa berjalan tanpa root, internet, kunci asli atau perubahan jaringan. Tes integrasi berizin tinggi dijalankan terpisah dan wajib membersihkan sumber daya uji meskipun gagal.
- Untuk perubahan koneksi, periksa efek pada profil lain, kondisi putus dan pemulihan. Simulasi tidak menggantikan bukti browser, Docker, reboot atau login VPS yang diwajibkan rencana.
- Jalankan tes terkait serta pemeriksaan format dan kualitas kode yang tersedia. Gunakan perintah yang benar-benar dikonfigurasi proyek. Jika belum tersedia, jelaskan pemeriksaan pengganti dan apa yang belum terbukti.
- Tinjau perubahan akhir, termasuk berkas baru. Periksa nama, duplikasi, kebocoran rahasia, perubahan di luar tugas dan kesesuaian dokumentasi.
- Perbarui README jika struktur atau cara pakai berubah. Ubah PRD hanya untuk keputusan produk yang disepakati. Centang pekerjaan di rencana setelah ada bukti. Biarkan pengujian yang belum dilakukan tetap terbuka.
- Sampaikan hasil dengan ringkas kepada pengguna. Sebutkan apa yang berubah, pemeriksaan yang berhasil atau gagal, dan pekerjaan atau risiko yang masih tersisa.
