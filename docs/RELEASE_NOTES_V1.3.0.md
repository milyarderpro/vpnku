# VPN Manager v1.3.0

## Yang baru sejak v1.2.1

- **Auto Resolve Duplicate IP** tersedia per profil tambahan dan bawaan **Off**, termasuk setelah upgrade. Jika dua profil terverifikasi memakai IP publik yang sama, fitur mempertahankan VPN utama dan koneksi tertua. Profil tambahan yang memenuhi syarat dapat direstart hingga tiga kali per konflik. Jika IP masih sama, profil yang sehat tetap online dan status menampilkan nama profil yang berbagi IP serta **3/3**. Baca peringatan gangguan sesi sebelum mengaktifkannya di menu **Reconnect** atau CLI. [Panduan Auto Resolve Duplicate IP](QUICK_START.md#auto-resolve-duplicate-ip)
- **Kill Switch Off** berlaku saat aktivasi pertama VPN utama. Pratinjau CLI dan Gum menjelaskan bahwa jaringan bawaan dan IP publik asli dapat dipakai saat tunnel terganggu. Upgrade mempertahankan pilihan **On** atau **Off** yang tersimpan. Konfigurasi lama tanpa nilai Kill Switch tetap memakai **On**. Restart terencana tetap memakai guard selama pergantian. [Kendali VPN utama](QUICK_START.md#kendali-vpn-utama)

## Instalasi dan upgrade

Setelah v1.3.0 tersedia sebagai rilis stabil, jalankan `vpn update` dari akun pemilik dan cek `vpn --version`. Upgrade mempertahankan profil, key, port SOCKS5, Autostart, jadwal reconnect, VPN utama, Exclude, dan Public Access. Aktivasi VPN tetap dilakukan oleh pemilik melalui langkah terpisah. [Panduan instalasi](QUICK_START.md#1-pasang-di-ubuntu-2404) · [Rilis stabil terbaru](https://github.com/milyarderpro/vpnku/releases/latest)
