# Exclude App di Ubuntu XFCE

**Keputusan produk F08.** Semua aplikasi terinstal harus bisa dipilih tanpa menambahkan nama ke kode. Pilih sekali. Buka lagi seperti biasa, dengan data dan login milik pengguna. Hanya aplikasi yang dipilih boleh memakai IP asli melalui aturan ini. Memeriksa IP dari jendela baru saja belum membuktikan fitur selesai.

**Status** · Evaluasi desain pada versi VPS `ad1c784`. Belum ada perubahan program. Ikuti [urutan implementasi](IMPLEMENTATION_PLAN.md#tahap-4--exclude-app) dan [panduan versi terpasang](QUICK_START.md#aplikasi).

## Pengalaman yang dituju

1. Pemilik melihat daftar aplikasi dari desktop, nama, sumber, jalur buka yang dikenali dan alasan jika belum kompatibel. Dua aplikasi bernama sama dibedakan dengan ID dan asalnya.
2. Pemilik memilih aplikasi. Pratinjau menjelaskan IP asli, DNS, akses lokal, proses turunan serta ikon dan cara buka mana yang tercakup. Simpan aturan setelah persetujuan. Jangan membuka aplikasi atau memindahkan koneksi yang sedang berjalan diam-diam.
3. Jika proses lama masih memegang profil, minta pengguna menyimpan pekerjaan dan menutupnya. Tampilkan status menunggu. Saat dibuka dari menu XFCE yang sama, aplikasi memakai profil biasa. Tutup dan buka lagi tanpa mengetik perintah atau memilih ulang akun.
4. Beberapa aplikasi terpilih bisa berjalan bersama. Aplikasi lain dan tujuan tanpa pengecualian tetap mengikuti VPN utama. Indikator membedakan aturan tersimpan, menunggu, sesi Direct terverifikasi, dan gagal. Tampilkan cakupan yang belum didukung sebelum memberi kesan semua ikon sudah dialihkan.
5. Saat izin dicabut, blokir jalur Direct sesi itu segera termasuk koneksi lama. Izinkan simpan pekerjaan sebelum keluar. Pembukaan berikutnya mengikuti jaringan biasa dengan data yang sama. Saat VPN utama mati, kebijakan blokir tetap berlaku untuk trafik tanpa izin.

**Contoh** · Pilih peramban dan klien pesan. Keduanya memakai IP fisik. Aplikasi ketiga memakai VPN. Nonaktifkan pengecualian klien pesan, buka kembali, lalu pastikan hanya klien pesan yang berpindah jalur dan riwayatnya masih ada.

## Temuan pada versi terpasang

| Bukti dari kode | Dampak |
|---|---|
| [direct.py](../src/vpn_manager/linux/direct.py) memeriksa empat nama, memasang profil di `/run`, membatasi D-Bus dan menyusun argumen per aplikasi. | Menambah nama saja tidak menyelesaikan penyimpanan login. Profil biasa tidak dihapus oleh sesi sementara. |
| [exclusions.py](../src/vpn_manager/services/exclusions.py) memvalidasi aturan tersimpan lewat daftar itu dan membatasi satu sesi. | Aturan lama mengingat pilihan, ikon biasa belum berubah. Pisahkan validitas data tersimpan dari ketersediaan aplikasi hari ini. |
| [main_guard.py](../src/vpn_manager/linux/main_guard.py) memegang satu antarmuka aplikasi. Peer, penanda sesi dan jurnal forwarding di [direct.py](../src/vpn_manager/linux/direct.py) tunggal. Docker otomatis khusus Chrome. | Dua aplikasi mandiri memerlukan identitas, rute dan pembersihan per sesi. |
| [admin.py](../src/vpn_manager/admin.py) membatasi data sesi yang masuk. | Pertahankan batas ini. Jangan mengubah peluncur menjadi fasilitas untuk menjalankan perintah bebas dengan hak admin. |

## Pilihan teknis

| Pilihan | Penilaian |
|---|---|
| Entri desktop per pengguna dan lingkungan jaringan terpisah per aplikasi | Kandidat pertama. Memakai kembali DNS, firewall dan pemulihan yang ada. Perlu bukti akses penyimpanan login, proses pembantu, localhost dan banyak sesi. |
| cgroup v2 dengan penandaan paket dan policy routing | Cadangan jika pemisahan jaringan menghalangi penggunaan normal. Masih memerlukan identifikasi sejak proses dimulai, pemisahan DNS, aturan koneksi lama dan perlindungan baru. Jangan membangun keduanya sekaligus. |
| Memantau nama proses setelah aplikasi berjalan | Tolak. Koneksi awal bisa sudah dibuat dan nama proses tidak cukup membedakan aplikasi. |
| Profil Direct terpisah yang disimpan | Tidak memenuhi kebutuhan membuka profil asli. Mode sementara yang ada tetap tersedia secara eksplisit. |

### Batas yang harus dibuktikan lebih dulu

- **Menu dan ikon.** Temukan entri XDG tanpa menjalankan isinya. Coba entri pengguna dengan ID desktop yang sama untuk aplikasi sistem. Simpan nama dan ikon. Jangan menimpa berkas paket atau konfigurasi milik pengguna. Jika ada konflik, laporkan. Uji klik sungguhan, aksi tambahan, argumen file/URL, ikon panel, salinan di desktop dan aplikasi default secara terpisah. Perubahan menu tidak menjamin ikon yang sudah disalin ikut berubah.
- **Cakupan umum.** Inventaris mencakup aplikasi native, Snap, Flatpak, AppImage, skrip dan entri D-Bus. Aplikasi tanpa entri desktop perlu jalur pendaftaran eksplisit. Ukur kompatibilitas menurut cara peluncuran, bukan daftar merek. Catat hasil untuk menu, panel, buka berkas/tautan, autostart, terminal, layanan dan proses yang sudah berjalan. Jangan menyatakan semua jalur tercakup jika hanya menu yang berhasil. Untuk jalur yang tidak dikelola, jelaskan bahwa kebijakan host tetap berlaku. Bila peluncuran terkelola gagal, hentikan dengan pesan yang jelas.
- **Profil dan login.** Jalankan sebagai pemilik pada sesi desktop yang benar. Gunakan direktori profil asli, konfigurasi XDG dan penyimpanan rahasia yang sama. Uji akses terbatas ke layanan yang diperlukan. Jangan membuka seluruh bus untuk mengakali kegagalan, menurunkan keamanan penyimpanan, menghapus kunci profil, menyalin kredensial atau menonaktifkan sandbox. Layanan eksternal tetap dapat meminta login ulang saat IP berubah.
- **Proses.** Jika ada proses biasa, termasuk proses latar belakang, jangan mengklaim Direct. Jangan buka profil yang sama lewat dua jalur. Bedakan proses pembantu internal dari aplikasi lain yang dibuka lewat tautan atau perintah. Aplikasi yang menyerahkan pekerjaan ke proses di luar sesi, menjalankan perintah umum atau memakai proxy lokal perlu bukti khusus sebelum didukung. Uji interaksi dengan layanan localhost. Jangan meneruskan semua trafik lokal untuk mengatasi kegagalan.
- **Keamanan.** Katalog dan ikon milik pengguna dibaca tanpa hak admin. Tangani Exec dan kode argumen sesuai spesifikasi, tanpa shell. Jangan mempercayai ID, jalur, isi desktop, argumen atau variabel lingkungan sebagai izin admin. Validasi identitas, pemilik dan perubahan target lagi sebelum memulai. Komponen admin hanya menyiapkan jaringan untuk izin yang sah. Rahasia dan URL pribadi tidak masuk log. Jangan membuka akses lintas pengguna.
- **Sesi dan pemulihan.** Identitas, peer, DNS, aturan Docker dan jurnal terpisah per sesi. Verifikasi rute dan DNS sebelum membuka aplikasi. Pertahankan kebijakan DROP, proteksi IPv6, isolasi SOCKS5, SSH/XRDP dan aturan pihak lain. Cabut izin sebelum membersihkan sumber daya. Tutup normal, crash, pencabutan atau kegagalan peluncuran A tidak boleh memutus B. Pulihkan sisa aturan otomatis tanpa menghapus data aplikasi.
- **Upgrade.** Pertahankan ID dan perilaku aturan lama, IP/subnet serta perintah sekali jalan. Jangan mengalihkan ikon lama atau membuka profil asli otomatis saat upgrade. Tawarkan migrasi eksplisit dengan pratinjau. Saat aplikasi diperbarui atau hilang, validasi ulang dan tandai aturan terkait jika identitas berubah. Saat dinonaktifkan atau dicopot, pulihkan integrasi desktop tanpa menghapus suntingan pengguna.

## Kapan dianggap selesai

Gunakan akun dan data tiruan di VM Ubuntu XFCE/XRDP. Buat sesi login lokal yang bertahan lintas pembukaan normal sebagai pembanding. Uji dari ikon asli ke Direct, tutup, buka lagi, lalu kembali ke VPN. Server lab memeriksa sumber koneksi dan sesi yang sama. Pastikan pengaturan serta data yang dibuat sebelum dan selama Direct tetap ada. Jangan mencetak token.

Buktikan dua aplikasi berbeda berjalan bersamaan, satu di antaranya nonbrowser. Pakai aplikasi kontrol yang sama sebagai target tambahan lewat data uji tanpa perubahan kode. Uji variasi entri lewat data tiruan. Tidak perlu memasang atau menguji setiap merek. Uji aplikasi kontrol, DNS, kegagalan tunnel, pencabutan dan pemulihan. Catat bentuk instalasi dan jalur buka yang lulus, gagal, atau belum diuji. Kelulusan contoh belum membuktikan semua aplikasi. Bila ada cakupan yang harus ditunda, minta keputusan pemilik sebelum mempersempit target rilis.

## Referensi desain

- [Desktop Entry](https://specifications.freedesktop.org/desktop-entry/latest-single/) dan [XDG Base Directory](https://specifications.freedesktop.org/basedir/latest/) menjelaskan ID, urutan pencarian, Exec dan aktivasi D-Bus. [XFCE Panel](https://docs.xfce.org/xfce/xfce4-panel/launcher) memiliki daftar peluncur sendiri.
- [Network namespaces](https://man7.org/linux/man-pages/man7/network_namespaces.7.html) menjelaskan pemisahan jaringan. [cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) menjelaskan pewarisan kelompok saat proses dibuat.
- [Penyimpanan sandi Chromium](https://chromium.googlesource.com/chromium/src/+/main/docs/linux/password_storage.md) dan [izin Flatpak](https://docs.flatpak.org/en/latest/sandbox-permissions.html) memberi contoh ketergantungan pada desktop dan sandbox.
