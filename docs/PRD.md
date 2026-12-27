# VPN Manager · MVP dan pengembangan setelah rilis

**Tujuan** · Rilis MVP untuk VPS Ubuntu 24.04 dengan XFCE. PC lokal hanya untuk pengembangan. Di VPS, pengguna memakai beberapa profil 1Browser lewat dua atau lebih proxy SOCKS5 independen, satu VPN utama untuk sistem dan pengecualian aplikasi, IP atau subnet. SSH dan akses desktop yang dipakai harus tetap tersedia.

Ikuti [plan](IMPLEMENTATION_PLAN.md) untuk progres dan [panduan CLI](QUICK_START.md) untuk perintah yang sudah ada.

## Batas dukungan MVP VPS

- Target memakai gateway IPv4 privat statis dan systemd-networkd. Gateway publik di luar cakupan MVP. Docker terpasang tanpa beban kerja aktif. Pertahankan localhost, akses admin, proxy independen dan perlindungan Docker bridge standar yang sudah ada saat aktivasi, termasuk restart Docker.
- Peluncur Direct harus bekerja pada sesi XFCE pemilik. Cakupan MVP meliputi sesi X11 XRDP dengan DISPLAY dinamis dan sesi Wayland milik pemilik.
- Jelaskan konfigurasi yang tidak didukung saat pratinjau. Tolak aktivasi dan upgrade VPN utama yang terdampak sebelum mengganti berkas atau mengubah jaringan. Instalasi khusus SOCKS5 tetap tersedia.
- Saat jaringan berubah, trafik tanpa izin tetap diblokir. Bridge baru boleh kehilangan konektivitas hanya jika terbukti tidak bocor. Jangan mengubah firewall pengguna untuk memaksakan kompatibilitas.

## Perilaku yang wajib dipertahankan

**Target v1.2.0 · Tahap 9, belum tersedia di v1.1.1.** Pemilik bebas memakai IP jaringan asal atau IP VPN utama. Proxy SOCKS5 tetap mandiri. Di v1.1.1, Disconnect masih mempertahankan blokir. [Rencana dan urutan kerja](IMPLEMENTATION_PLAN.md#tahap-9--v120)

| Kondisi | Sistem dan Docker bridge | Proxy 1 | Proxy 2 | Direct dan akses admin |
|---|---|---|---|---|
| Sebelum aktivasi utama | Jaringan bawaan | VPN 1 | VPN 2 | Sesuai konfigurasi |
| Utama aktif | VPN utama | VPN 1 | VPN 2 | Sesuai izin |
| Disconnect manual atau `vpn down vpnmain` | Jaringan bawaan, IP asli | VPN 1 | VPN 2 | Akses admin tetap, aturan tersimpan |
| Gangguan, Kill Switch On | Diblokir hingga pulih atau Disconnect | VPN 1 | VPN 2 | Sesuai izin |
| Gangguan, Kill Switch Off | Jaringan bawaan, IP asli | VPN 1 | VPN 2 | Akses admin tetap, aturan tersimpan |
| Restart atau ganti server saat online | Tidak beralih sementara ke IP asli | VPN 1 | VPN 2 | Sesuai izin |
| VPN 1 atau proksinya mati | Tetap di jalurnya | Gagal tanpa jalur cadangan | VPN 2 | Tetap tersedia |

Berlaku saat jaringan fisik dan layanan pendukung sehat. Komunikasi lokal seperti Hermes ke 9Router tetap lokal. Prioritas jalur adalah kebutuhan lokal, admin dan transport VPN yang terbatas, isolasi profil, aplikasi Direct, tujuan Direct, lalu VPN utama. Aturan global tidak boleh membebaskan trafik profil.

## Kendali pemilik untuk VPN utama

- **Pratinjau** hanya membaca kondisi dan menunjukkan dampak serta alasan bila aktivasi tidak aman. Tidak ada perubahan jaringan, timer, berkas atau layanan.
- **Aktivasi** terpisah dari instalasi. Pemilik memilih profil khusus tanpa port proxy. Selama menunggu konfirmasi, timer memulihkan kondisi sebelumnya jika waktu habis. Beri tahu pemilik bila kondisi sebelumnya memakai IP asli.
- **Pemakaian harian.** Setelah setelan awal, Connect memakai lokasi dan key terakhir. Disconnect mengembalikan rute dan DNS bawaan, termasuk kebijakan IPv6 semula, lalu menjeda reconnect sampai Connect atau boot berikutnya. Tampilkan dampak IP asli sebelum memilih. Tidak perlu perintah recovery, ID transaksi atau pengaturan ulang. Profil utama tetap terlihat walau offline.
- **Kill Switch On/Off.** Mulai v1.3.0, aktivasi pertama VPN utama memakai **Off**. Pratinjau menunjukkan bahwa IP asli dapat digunakan saat gangguan. Upgrade mempertahankan pilihan On atau Off yang tersimpan. Konfigurasi lama tanpa nilai ini tetap memakai On seperti pada v1.2.1. Off mengizinkan internet biasa saat koneksi VPN gagal. Pilihan terpisah dari Autostart dan tidak mengubah isolasi proxy. Gangguan berarti tunnel benar-benar terputus, bukan sekadar kegagalan satu pemeriksaan IP atau DNS. Bedakan pilihan pengguna dari perlindungan yang benar-benar aktif.
- **Upgrade.** Pemasangan tidak mengubah koneksi, aturan atau kondisi terblokir yang sudah ada. Jelaskan perubahan arti `vpn down` pada catatan rilis, termasuk untuk pengguna skrip. Saat sudah terblokir, pemilik tetap bisa memilih Disconnect untuk kembali ke internet biasa. Jangan menyimpulkan Disconnect dari status Offline saja.
- **Ganti lokasi atau key.** Gunakan alur profil biasa pada profil utama yang sama. Saat offline cukup simpan. Saat online periksa dulu, lalu sambungkan ke pilihan baru. Jika gagal, pulihkan server, key dan kebijakan sebelumnya. Pertahankan Exclude, Public Access, Autostart dan semua profil proxy. IP setelah tersambung kembali boleh berbeda.

## F18 · Auto Resolve Duplicate IP

**Keputusan untuk v1.3.1 · belum diterapkan.** [Perilaku v1.3.0](QUICK_START.md#auto-resolve-duplicate-ip) masih berlaku sampai rilis berikutnya.

- Auto Resolve bawaan On per profil tambahan, termasuk profil lama. Pada v1.3.0 Off dan belum diatur sama-sama tidak memiliki berkas pengaturan. Beri tahu pengguna sebelum upgrade bahwa Off lama tidak dapat dibedakan. Mulai v1.3.1 simpan pilihan Off secara eksplisit dan pertahankan saat upgrade. Off mengizinkan duplikat, tetap mengikuti isolasi SOCKS5.
- Saat On, tahan trafik pengguna sampai DNS, jalur proxy dan keunikan IP publik terverifikasi. Periksa segera saat Connect, Restart, Autostart, recovery, jadwal, ganti lokasi atau key dan saat mengaktifkan proxy. Jangan menunggu timer untuk pemeriksaan awal. Bedakan probe internal dari trafik pengguna. Hasil yang belum pasti tetap diblokir dan diperiksa ulang otomatis. Jangan menyalakan proxy yang sengaja dihentikan.
- Bandingkan semua profil aktif termasuk VPN utama. Periksa dan izinkan trafik secara berurutan agar koneksi bersamaan tidak lolos dengan IP sama. Selalu pertahankan VPN utama, lalu koneksi terlama. Jika urutan tidak diketahui atau seri, prioritaskan nomor profil terkecil dengan nama sebagai pembeda terakhir. Jangan restart profil Off atau mengganggu profil sehat di luar konflik. Jika IP profil On sama dengan profil Off, tahan dan pulihkan profil On meski lebih lama. Jangan mengizinkannya memakai IP yang masih duplikat.
- Selama konflik, tahan proxy yang kalah dan sambungkan ulang satu per satu. Tiga percobaan pertama langsung, lalu tunggu 30, 60, 120, 180 dan 300 detik. Lanjutkan setiap 300 detik tanpa batas sampai unik atau dibatalkan. Hitung jeda sejak percobaan selesai. Restart otomatis tidak mereset hitungan. Periksa lagi sebelum restart. Pertahankan lokasi, key, port, pilihan proxy, Autostart dan jadwal. Disconnect manual menghentikan percobaan. Off membatalkan resolusi konflik.
- Jika IP berubah di tengah sesi, gunakan pemantauan yang ada. Ketika konflik terdeteksi, blokir trafik dan tutup sesi proxy yang kalah sebelum pemulihan. Perubahan dari provider dapat terjadi di antara pemeriksaan. Jangan menjanjikan deteksi seketika atau jaminan provider memberi IP berbeda.
- Tampilkan Checking, Resolving, Blocked beserta alasan dan waktu coba ulang, atau Online saat siap. Buktikan di lab dengan trafik SOCKS5 nyata, termasuk koneksi bersamaan, retry setelah tiga kali, pembatalan dan pemulihan tanpa intervensi. Installer tetap tidak mengubah koneksi aktif saat pemasangan.

## F12 · Reconnect v1.2.0

**9A · Auto Reconnect.** Selama pemilik masih meminta koneksi, gangguan sementara tidak boleh membuat profil berhenti mencoba selamanya. Berlaku untuk profil yang dinyalakan manual maupun lewat autostart. Autostart hanya menentukan perilaku setelah boot.

- Gunakan jeda 20, 40, 80, 120 detik, lalu 5 menit berulang. Ini waktu tunggu minimum sampai pemeriksaan berikutnya. Saat memasuki jeda 5 menit, sebarkan waktu antarprofil. Pertahankan percobaan awal segera saat boot dan saat link utama hilang. Kembali ke pemantauan biasa setelah sehat.
- Jika hanya SOCKS5 yang gagal, pulihkan layanan proxy profil itu tanpa memutus tunnel sehat. Jangan menyalakan proxy yang sengaja dihentikan. Jangan beralih ke IP host saat VPN profil gagal.
- Untuk profil tambahan, coba alamat lain yang valid dari nama server yang sama bila tersedia. Pertahankan negara, konfigurasi, peer, key dan port lokal. VPN utama tetap memakai endpoint numerik tervalidasi dan perlindungan yang sudah ada. Jangan melepas kill switch untuk mencari alamat.
- Disconnect manual membatalkan pemulihan profil. Saat konflik key, perubahan konfigurasi tertunda atau konfigurasi tidak valid, hentikan tindakan yang akan gagal sampai penyebabnya hilang atau pemilik memperbaikinya. Tampilkan alasan singkat. Jangan memutus profil lain.
- IP publik setelah pulih boleh sama atau berbeda. Tidak ada kewajiban mendapat IP baru. Saat gangguan VPN utama, ikuti pilihan Kill Switch di 9B.

**9C · Scheduled Reconnect.** Pemilik dapat menjadwalkan Restart pada profil sehat, termasuk VPN utama. Bawaan Off. Pilih 30 menit, 1, 3, 6, 12, 24 jam atau interval khusus. Jelaskan bahwa sesi aktif bisa terputus dan pergantian IP tidak dijamin. Tampilkan IP sebelum dan sesudah bila terverifikasi. Pertahankan lokasi, key, port dan isolasi profil lain.

Jadwal tersimpan, dihitung ulang setelah koneksi berhasil dan tidak menyalakan profil offline. Putus manual menjeda jadwal. Saat gagal, pemulihan 9A mengambil alih sampai sehat. Restart terjadwal tidak boleh membuka jalur IP asli selama pergantian. [Alur menu](GUM.md#reconnect-v120)

## Kriteria penerimaan

ID dipertahankan agar hasil audit lama tetap bisa ditelusuri.

| ID | Hasil yang diperlukan |
|---|---|
| F01–F02 | Instalasi ulang menjaga data dan tidak mengaktifkan VPN utama. Impor WireGuard tervalidasi, tanpa perintah tambahan. Tolak konflik port dan kunci. Penggantian gagal bisa dipulihkan. |
| F03–F04 | Dua profil dan satu utama bisa aktif bersamaan. Port tersimpan tetap di 127.0.0.1. Profil yang dipilih lewat autostart kembali aktif setelah reboot. Tidak terbuka ke jaringan luar. |
| F05 | AI menyerahkan alamat SOCKS5 dan hasil cek teknis. Hanya pengguna menguji 1Browser. Proxy sehat tidak membuktikan semua trafik browser terisolasi. |
| F06–F07 | Satu profil utama terpisah dari profil proxy. DNS mengikuti jalur. Blokir IPv6 internet yang tidak tercakup. Cegah kebocoran koneksi lama dan baru saat pergantian atau restart, termasuk Docker bridge. Saat gangguan dan boot ikuti pilihan Tahap 9. Tolak aktivasi jika perlindungan tidak bisa dipastikan. Untuk MVP, unit `nftables.service` harus absen atau dalam kondisi mask permanen dan tidak berjalan. Laporkan status perlindungan terpisah dari koneksi dan IP. |
| F08 | Izinkan IP atau subnet tertentu. [Exclude App](EXCLUDE_APP.md) menargetkan semua aplikasi terinstal tanpa daftar nama dalam kode. Pilihan bertahan setelah restart. Buka aplikasi seperti biasa di XFCE dengan profil, data dan sesi login asli. Dukung beberapa aplikasi sekaligus dan pencabutan per aplikasi. Pertahankan mode sekali jalan terpisah. Peringatkan penggunaan IP asli. Tolak rute seluruh internet, konflik jalur terlindungi dan penggunaan ulang proses yang salah. Pencabutan juga berlaku pada sesi lama. |
| F09–F10 | SSH dan Remmina ke XRDP sama-sama memakai IP Tailscale. Pertahankan kedua jalur saat VPN aktif, terputus dan tersambung ulang. Verifikasi login baru lewat Tailscale pada setiap kondisi dan setelah boot. Jangan membuka port admin baru. Sebelum perubahan berisiko, simpan kondisi terakhir yang baik dan pasang timer pemulihan independen. Tanpa konfirmasi, pulihkan walau terminal tutup atau mesin reboot. Pemulihan eksplisit dapat mengembalikan IP asli. |
| F11 | Periksa DNS dan IP saat tersambung, tersambung ulang atau diminta. IP boleh berubah. Cocokkan IP tunnel dan proxy. Jika IP aktif belum diketahui atau sama, syarat IP unik gagal. |
| F12 | Autostart hanya untuk profil pilihan. Ikuti [pemulihan dan jadwal](#f12--reconnect-v120). Putus manual tidak memicu sambung ulang. Setelah Disconnect manual, boot tanpa autostart tetap memakai jaringan bawaan. Jika autostart aktif dan Kill Switch On, lindungi sejak awal boot sebelum mencoba menyambung. Setelah gangguan saat On, reboot tidak boleh menghapus blokir yang masih diminta. |
| F13–F14 | CLI ringkas berbahasa Inggris, detail opsional, log tersaring. Pertahankan JSON versi 1, satu objek tanpa dialog, kode keluar 0–4. Agen hanya boleh memakai hak yang diberikan. |
| F15 | Instalasi dan pencopotan hanya menyentuh komponen milik proyek. Pertahankan data pengguna secara bawaan. Jelaskan dampak pencopotan terhadap perlindungan. |

### Penerimaan Exclude App

- Tampilkan aplikasi secara dinamis dan jelaskan cakupan sebelum menyimpan. Mengingat aturan belum membuktikan jalur aktif. Jangan tampilkan sukses bila perintah dialihkan ke proses lama atau ada jalur yang belum dapat dijamin.
- Cek manual cukup membuka Chrome yang dikecualikan dari ikon biasa dan memastikan IP publik sama dengan IP asli jaringan. Gunakan profil bawaan tanpa menguji akun atau memeriksa isinya. Aplikasi lain tetap terlindungi dan pencabutan memutus jalur Direct lama.
- Bukti IP Chrome dengan profil sementara tetap sah untuk mode lama. F08 umum masih terbuka. Pengujian memakai contoh lintas jenis peluncuran, tanpa daftar aplikasi wajib dari pemilik. Setiap pengurangan cakupan perlu keputusan pemilik.

## Keputusan terpisah

| Keputusan | Syarat |
|---|---|
| Merge tahap | Checklist teknis tahap lulus pada kandidat terkait. Tidak ada risiko keamanan, kehilangan akses atau data, maupun kegagalan fungsi inti yang belum ditangani dalam cakupan dukungan. |
| Rilis MVP VPS | Di lingkungan uji terpisah yang mewakili VPS Ubuntu XFCE, buktikan gateway, DNS, isolasi, Direct sesuai F08, boot, akses admin dan pemulihan. |
| Aktivasi VPS produksi | Wajib ada persetujuan khusus, pratinjau yang cocok dengan konfigurasi teruji, konsol independen dari Tailscale dan rollback yang sudah terbukti. Pertahankan sesi awal dan konfirmasi hanya setelah login SSH serta akses desktop baru berhasil. |

## Batas keamanan dan rilis

- Satu pemilik tepercaya per mesin. Aplikasi lokal dapat memakai loopback. Operasi jaringan berizin tinggi memeriksa pemanggil dan tindakan. Perubahan utama, Direct, hapus dan pemulihan khusus pemilik. Jangan memberikan sudo bebas atau kunci ke agen. JSON bukan pembatas izin.
- Simpan kunci di direktori root 0700, berkas 0600. Jangan tampilkan rahasia di log, argumen, JSON atau Git. Kunci transaksi dan simpan secara atomik. Pertahankan Netplan, gateway dan aturan pihak lain.
- Instalasi biasa tidak mengaktifkan layanan boot baru atau mengubah jalur jaringan. Kebocoran, kehilangan akses admin, rahasia terlihat atau status siap yang salah menghalangi rilis terkait.
- Pengembangan dan rilis terpisah. Gunakan bukti lab yang sesuai dan uji selisih terhadap VPS target. Pengujian browser tidak menghambat pengerjaan VPN. Klaim keamanan 1Browser menunggu [uji pengguna](TESTING.md#pengujian-manual-1browser-oleh-pengguna).

## Pengembangan setelah v1.0.0

Bagian ini mencakup fitur yang sudah tersedia dan rencana berikutnya. [Plan](IMPLEMENTATION_PLAN.md#tahap-5--akses-admin-publik) mencatat urutan dan bukti. Instalasi atau update tidak mengaktifkan pengecualian baru.

### Performa pemantauan banyak profil

Target awal adalah sekitar 10 VPN tambahan aktif bersamaan dengan satu port SOCKS5 berbeda per profil. Hindari batas jumlah profil buatan. Kapasitas bergantung pada sumber daya VPS, port, kunci dan penyedia. Uji bertahap hingga 50 profil, lalu ukur lagi sesuai kebutuhan. Pemantauan rutin harus bisa berjalan bersama pembacaan menu. Pertahankan satu profil aktif per key, isolasi per proxy dan perlindungan pemulihan VPN utama.

Perubahan lokal profil di menu memperbarui metadata atau hasil pemeriksaan profil itu. Beranda membedakan waktu pemeriksaan lengkap dari waktu pemeriksaan per profil. Backend tetap memeriksa izin dan keadaan saat operasi dimulai. Refresh dan diagnosis lengkap mengambil kondisi terkini semua profil.

### F16 · Akses admin publik opsional

- **Izin terbatas (5B).** Izin SSH dan XRDP terpisah, awalnya mati. Pemilik menentukan layanan, port lokal dan sumber yang diizinkan.
- **Public Access (5C).** Pada instalasi baru, Automatic menjadi pilihan bawaan saat pengguna mengaktifkan VPN utama. Jelaskan bahwa layanan yang sudah diizinkan provider dan firewall bisa tetap dijangkau dari internet. Instalasi dan upgrade tidak mengubah jaringan atau memperluas izin lama.
- **Automatic** mengembalikan balasan koneksi publik yang masuk melalui jalur asal, untuk layanan lokal TCP dan UDP melalui IPv4 tanpa daftar IP atau port manual. **Restricted** mempertahankan batas layanan dan sumber seperti 5B. **Disabled** meniadakan pengecualian balasan publik. Pertahankan SSH dan XRDP lewat Tailscale pada semua mode.
- Hanya balasan yang dapat dicocokkan dengan koneksi masuk yang boleh memakai jalur ini. Koneksi baru dari VPS ke klien yang sama tetap mengikuti kebijakan VPN, termasuk saat tunnel putus. Pertahankan DNS, kill switch, Direct dan isolasi SOCKS5. Jangan membuka port, mengubah listener, NAT provider atau firewall pengguna. Target tetap IPv4 melalui NAT dengan gateway privat.
- Jika pemetaan atau jalur balik tidak pasti, jelaskan penyebabnya sebelum perubahan. Gunakan pratinjau, konfirmasi pemilik dan pemulihan independen F09–F10. Akses publik tidak menggantikan konsol provider.

### F17 · Kunci dan lokasi WireGuard

- Satu profil memiliki satu referensi kunci klien. Beberapa profil boleh menyimpan referensi yang sama. Kelola tambah, daftar, detail, ubah nama, penetapan dan hapus lewat CLI. Simpan sekali dengan izin khusus root. Identitas tampilan berasal dari public key klien. Tolak penghapusan selama masih dirujuk profil atau pemulihan.
- Impor otomatis memakai kunci valid dari file. Pakai kembali referensi yang cocok. Bila kosong, hilang atau berisi `<insert_your_private_key_here>`, pengguna memilih sumber kunci. Tolak nilai rusak, duplikat kolom atau pilihan yang bertentangan. Jangan mengubah file sumber. [Alur lengkap](GUM.md#import-profile)
- Satu private key klien hanya boleh dipakai oleh satu profil aktif pada satu waktu, termasuk VPN utama. Aturan ini tetap berlaku meski server atau negara berbeda. Periksa identitas lengkap kunci klien saat koneksi manual, autostart, reconnect dan penggantian. Jika terjadi konflik, sebutkan profil yang sedang memakai kunci dan tolak koneksi baru tanpa memutus profil aktif.
- Ganti lokasi atau key profil utama maupun tambahan dengan mempertahankan ID, port bila ada, autostart, kebijakan reconnect dan pilihan kunci. Pertahankan kondisi offline. Pulihkan konfigurasi sebelumnya jika penggantian gagal. Jaga profil lama dan VPN utama saat migrasi. [Aturan kunci](GUM.md#private-keys)

### F13–F14 · Menu Gum opsional

**Target v1.3.1** · Terapkan [navigasi ringkas](GUM.md#navigasi-ringkas) di seluruh menu. Tampilkan nilai di samping tindakan, pangkas halaman perantara dan kembalikan hasil ke layar asal. Pertahankan fokus, isian, konfirmasi tindakan berisiko dan pemulihan transaksi.

Gunakan [desain Gum](GUM.md) untuk `vpn menu` di SSH dan XFCE. Pakai operasi serta izin CLI yang sama. CLI dan JSON tetap dapat berjalan tanpa Gum dan tanpa dialog. Tampilkan hanya kemampuan yang tersedia. Keputusan berisiko tetap di tangan pemilik.

**Ditunda setelah MVP VPS** · Topologi di luar VPS target, konektivitas otomatis bridge baru dan fitur Tailscale di luar kebutuhan akses admin.

**Di luar MVP** · Penguncian dan persetujuan IP, pemantauan IP berkala di luar reconnect, rotasi paksa sampai IP berubah, pengecualian domain, peluncuran aplikasi lewat profil VPN tambahan, aturan per kontainer, dashboard baru, SDK browser, sinkronisasi, backup umum dan pembaruan otomatis. Salinan pemulihan transaksi tetap wajib.
