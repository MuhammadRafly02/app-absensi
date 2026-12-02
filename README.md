# Absensi Satpam PTPN

Aplikasi absensi mobile untuk Satuan Pengamanan PT Perkebunan Nusantara. Terdiri dari:

- **Aplikasi mobile (PWA)**: bisa dipasang di layar utama HP Android/iPhone, dengan akses GPS, kamera, QR, NFC, biometrik HP, dan mode offline.
- **Backend**: Python Flask + SQLite (REST API), waktu resmi dari server (WITA).
- **Dashboard Admin/HR & Atasan**: tampilan desktop dengan sidebar, otomatis menyesuaikan di HP.

## Cara Menjalankan

1. Pastikan Python 3.10+ terpasang.
2. Klik dua kali `jalankan.bat`, atau jalankan manual:
   ```
   cd backend
   pip install -r requirements.txt
   python app.py
   ```
3. Buka `http://localhost:5000`.

### Akses dari HP

Server otomatis membuka **dua alamat**: HTTP (`http://localhost:5000`, untuk komputer ini) dan HTTPS (`https://<IP-komputer>:5443`, untuk HP). Alamat HTTPS yang benar ditampilkan di jendela server saat dinyalakan.

Kamera, GPS, dan biometrik hanya berjalan di **HTTPS** (kecuali `localhost`), jadi di HP buka alamat HTTPS tersebut. Browser akan menampilkan peringatan sertifikat karena sertifikatnya buatan sendiri; pilih **Lanjutkan / Advanced → Proceed**. Setelah itu pilih **Tambahkan ke Layar Utama / Instal aplikasi**. Jika dibuka lewat HTTP, aplikasi menampilkan pita peringatan dengan tautan ke versi HTTPS.

Port bisa diganti: `python app.py --port 5001 --https-port 5444`. Jika muncul pesan "Port sudah dipakai", ada server lama yang masih berjalan; tutup jendelanya terlebih dulu.

Untuk penggunaan resmi, pasang di server dengan domain dan sertifikat SSL (misalnya Nginx + Let's Encrypt). Sidik jari/Face ID HP (WebAuthn) **wajib memakai nama domain**, tidak bisa memakai alamat IP.

### Jika muncul pesan error saat absen

| Pesan | Penyebab & solusi |
|---|---|
| "Anda berada … m dari … Absen hanya bisa dalam radius …" | Titik lokasi belum diatur. Admin: menu **Lokasi, QR & NFC** → Ubah → atur koordinat pos jaga & radius. |
| "Akun ini sudah terdaftar di perangkat lain" | Satu akun hanya untuk satu HP. Admin: menu **Pegawai** → Ubah → **Reset Perangkat**. |
| "Wajah tidak terdeteksi" | Hanya muncul bila admin mengaktifkan *Tolak jika wajah tidak terdeteksi* di Pengaturan. Secara bawaan nonaktif (absen tetap diterima dan ditandai). |
| Kamera/GPS tidak jalan | Halaman dibuka lewat HTTP. Gunakan alamat HTTPS. |

## Akun Awal

| Peran | Login | Password | PIN |
|---|---|---|---|
| **Admin HR** | `admin` / `ADM001` / `admin@ptpn.co.id` | `Admin@12345` | `123456` |
| Atasan (Danru) | `danru` / `SPV001` | `Danru@123` | `222222` |
| Satpam | `satpam1` / `SAT001` | `Satpam@123` | `111111` |
| Satpam | `satpam2` / `SAT002` | `Satpam@123` | `111111` |

> **Segera ganti password admin** di menu Profil setelah login pertama. Akun atasan dan satpam di atas hanya dibuat otomatis pada database yang baru; pada database yang sudah berjalan akun tersebut dapat sudah dihapus admin lewat Dashboard.

Langkah awal setelah login sebagai admin:
1. **Lokasi, QR & NFC**: ubah titik "Kantor Pusat PTPN" ke koordinat pos jaga yang sebenarnya (gunakan peta atau tombol *Gunakan lokasi saya*), lalu atur radius.
2. **Pegawai**: tambahkan anggota satpam, atasan, shift default, dan gaji pokok.
3. **Jadwal & Shift**: atur rotasi shift (contoh pola `P,P,S,S,M,M,L,L`).
4. **Hari Libur**: masukkan libur nasional.
5. **Pengaturan**: pilih metode verifikasi yang diwajibkan.

## Fitur

| # | Fitur | Implementasi |
|---|---|---|
| 1 | Login & peran | Password atau PIN 6 digit; peran Satpam, Atasan/Danru, Admin HR; kunci akun 5 menit setelah 5 kali gagal |
| 2 | Absen masuk/pulang | Waktu diambil dari **server**, bukan dari jam HP |
| 3 | Riwayat | Rekap harian & bulanan: hadir, terlambat, jam kerja, lembur, cuti/izin/sakit, alpha |
| 4 | Dashboard HR | Status real-time (diperbarui tiap 15 detik), tren 7 hari, persetujuan tertunda, filter "mencurigakan" |
| 4a | Dashboard Admin | Admin hanya melihat Dashboard: hadir, terlambat, cuti/izin/sakit, belum absen, tombol **Tambah Anggota** (ID pegawai unik, dicatat juga ke `dataset/pegawai.xlsx` dengan cadangan di `dataset/backup/`), **Hapus** pegawai permanen (wajib mengetik ID; cadangan database di `backend/data/backup/`), **Password** (reset password pegawai, ditampilkan sekali; password lama tidak bisa dilihat karena tersimpan sebagai hash), **Profil** (admin mengatur nama, username, email, shift default, atasan, dan mengunggah foto pegawai; foto disalin ke `dataset/foto_wajah/<ID>.jpg` dan kolom `foto_wajah` di Excel; pegawai sendiri hanya dapat mengubah username & email lewat menu Profil), **Pengenalan Wajah** (pegawai mendaftarkan wajahnya sendiri di menu Profil: 3–5 foto kamera → embedding terenkripsi + satu foto referensi yang dapat dilihat admin; saklar "Wajib verifikasi wajah saat absen": wajah harus dikenali sebagai pemilik akun, UNKNOWN/ambigu/tidak sesuai akun ditolak dan tidak dicatat; pendaftaran ulang hanya setelah admin menghapus data wajah; status tercatat di kolom `status_wajah` pada `dataset/pegawai.xlsx`), **Pengumuman** (kirim ke semua pegawai aktif sebagai notifikasi dan tampil di beranda mereka), serta **Riwayat Absensi** per rentang tanggal (cari ID/nama, filter departemen) yang dapat diunduh ke Excel/CSV |
| 5 | GPS & geofencing | Radius per lokasi, divalidasi di server (rumus haversine) |
| 6 | Selfie & liveness | Selfie dengan instruksi gerak; server mendeteksi wajah (OpenCV), menilai liveness dari selisih antar-frame, dan menghitung kemiripan dengan foto referensi |
| 7 | QR / NFC | QR statis (dicetak) & QR dinamis (berganti setiap 30 detik, anti-foto); tag NFC ditulis langsung dari aplikasi (Chrome Android) |
| 8 | Fingerprint | Biometrik HP (WebAuthn) + endpoint integrasi mesin sidik jari (`/api/integrations/fingerprint` dengan API key) |
| 9 | Cuti/izin/sakit | Lampiran surat dokter, saldo cuti tahunan, persetujuan atasan |
| 10 | Shift & jadwal | Shift pagi/siang/malam (shift lintas tengah malam didukung), pola rotasi, hari libur |
| 11 | Lembur | Pengajuan manual + deteksi otomatis dari jam pulang, persetujuan, perhitungan upah |
| 12 | Koreksi absen | Pengajuan → disetujui → data absen diperbarui otomatis dan dicatat di audit log |
| 13 | Notifikasi | Pusat notifikasi, notifikasi sistem (perlu izin browser), pengingat sebelum shift, pengumuman |
| 14 | Laporan | Excel & PDF berlogo: rekap, detail harian, keterlambatan, lembur, payroll |
| 15 | Payroll | Upah lembur sesuai Kepmenakertrans 102/2004, potongan telat per menit, potongan alpha |
| 16 | Offline | Aplikasi tetap terbuka tanpa internet; absen disimpan di HP lalu dikirim otomatis. Waktunya dikoreksi dengan selisih jam HP terhadap server (maks. 48 jam) |
| 17 | Deteksi fake GPS | Koordinat statis, akurasi tidak wajar, lokasi kedaluwarsa, koordinat identik, perpindahan mustahil (>250 km/jam) |
| 18 | Satu akun satu HP | Akun terikat ke perangkat pertama; admin dapat mereset perangkat |
| 19 | Audit log | Semua perubahan data dicatat: siapa, apa, kapan, data sebelum/sesudah, dan IP |

### Keterbatasan

- **Deteksi root/jailbreak dan aplikasi fake GPS secara langsung** tidak bisa dilakukan dari aplikasi web. Aplikasi ini memakai heuristik di server. Jika perlu deteksi tingkat sistem, buat aplikasi native (Flutter/Kotlin) yang memanggil API yang sama.
- **Push notification saat aplikasi tertutup** memerlukan Firebase Cloud Messaging / Web Push (VAPID) dan HTTPS. Saat ini notifikasi muncul ketika aplikasi terbuka atau berjalan di latar belakang.
- **Pengenalan wajah** memakai embedding lokal (YuNet + SFace, via OpenCV; model ONNX di `backend/models/`, diunduh otomatis saat pertama dipakai bila belum ada). Pegawai mendaftarkan 3–5 foto sendiri di menu Profil; vektor embedding disimpan terenkripsi dengan kunci `backend/data/face.key` (satu foto referensi juga disimpan agar admin dapat memeriksa) — **cadangkan kunci ini bersama database**, tanpa kunci template tidak terbaca. Ambang kemiripan (`face_threshold`, bawaan 0.45) belum dikalibrasi dengan data wajah pegawai Anda; ukur FAR/FRR dengan foto uji nyata sebelum dipakai resmi. Deteksi liveness masih sederhana (selisih antar-frame) dan tidak menjamin tahan terhadap foto/video di layar.

## Integrasi Mesin Fingerprint

```
POST /api/integrations/fingerprint
X-API-Key: <lihat menu Pengaturan>
{"nip": "SAT001", "type": "auto", "timestamp": "2026-12-01T06:58:00+08:00", "device_sn": "ZK123"}
```
`type`: `in`, `out`, atau `auto` (otomatis menentukan masuk/pulang).

## Struktur

```
jalankan.bat   Menjalankan server (instal paket lalu python app.py)
backend/       Flask API: app.py, config.py, core.py, db.py, recap.py, dataset_sync.py (sinkron Excel),
               face.py (liveness sederhana), face_engine.py (deteksi + embedding wajah), facedb.py (template terenkripsi),
               photostore.py (database foto terpisah),
               routes/ (auth, attendance, admin, facereg, reports, requests), models/ (model wajah ONNX)
dataset/       pegawai.xlsx (data pegawai + foto di kolom foto_wajah), foto_pegawai.db (database foto terenkripsi),
               foto_wajah/ (salinan berkas foto <ID>.jpg), backup/ (cadangan otomatis Excel)
frontend/      PWA (index.html, css/, js/, img/, sw.js, manifest.webmanifest)
tests/         Tes otomatis (pytest)
```

Foto pegawai disimpan di tiga tempat yang saling sinkron: database foto terenkripsi `dataset/foto_pegawai.db` (sumber utama, kunci = ID pegawai), gambar di kolom `foto_wajah` pada `dataset/pegawai.xlsx`, dan salinan berkas `dataset/foto_wajah/<ID>.jpg`; aplikasi juga menyimpan satu salinan untuk avatar di `backend/data/uploads/`. Tombol **Sinkronkan Excel & Foto** di dashboard membangun ulang Excel dari database. Foto di Excel/berkas **tidak terenkripsi** — lindungi folder `dataset/`.

Data (database SQLite, foto aplikasi, dan kunci enkripsi template wajah `face.key`) tersimpan di `backend/data/`; cadangan otomatis sebelum penghapusan pegawai ada di `backend/data/backup/`. Cadangkan folder `backend/data/` dan `dataset/` secara berkala. Folder `__pycache__` dan `.pytest_cache` dibuat otomatis dan aman dihapus kapan saja.

Zona waktu aplikasi: WITA (UTC+8). Dapat diganti lewat variabel lingkungan `ABSENSI_TZ_OFFSET` dan `ABSENSI_TZ_LABEL`.

## Tes

```
python -m pytest tests -q
```
