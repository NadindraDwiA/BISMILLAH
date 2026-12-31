# PhoneCast

Aplikasi desktop Windows untuk menangkap **layar** dan **kamera** HP Android
lewat kabel USB, lalu menampilkannya di jendela terpisah yang siap diambil OBS
Studio (Window Capture) — termasuk **audio internal HP**. PhoneCast memakai
`scrcpy-server` v5.2 resmi di HP sebagai encoder (H.264 + Opus/AAC) dan klien
PC sendiri berbasis Python + PySide6 + PyAV.

## Prasyarat

- Windows 11 64-bit.
- Python 3.14 (64-bit) terpasang dan bisa dipanggil sebagai `python`.
- Android SDK **platform-tools** (`adb.exe`). PhoneCast mencari `adb` di:
  - variabel lingkungan `ADB` (path lengkap `adb.exe`),
  - `ANDROID_HOME` / `ANDROID_SDK_ROOT` (`<root>\platform-tools\adb.exe`),
  - `%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe`,
  - `PATH`.
- Kabel USB **data** (bukan kabel charge-only), sebaiknya langsung ke port
  laptop (bukan hub).
- HP Android dengan **USB debugging** aktif dan izin RSA ("Allow USB
  debugging") disetujui. Untuk Xiaomi 14T Pro (HyperOS 3 / Android 16) sudah
  didukung: aktifkan Developer options → **USB debugging**, sambungkan kabel,
  lalu centang "Always allow" pada dialog izin RSA di HP.
- Syarat versi Android:
  - Layar: Android 5+ (API 21+).
  - Audio internal: Android 11+ (API 30+).
  - Kamera: Android 12+ (API 31+).
  - Di bawah versi tersebut opsi terkait dinonaktifkan otomatis di UI dengan
    tooltip alasannya.

## Pertama kali menjalankan

1. Buka folder `tools\phone-cast`.
2. Jalankan `run.bat` (klik dua kali atau dari Command Prompt).
   - Jika `.venv` belum ada, skrip akan membuat virtualenv dan memasang
     dependensi dari `requirements-dev.txt` (butuh internet pada run pertama).
   - Setelah itu skrip menjalankan `.venv\Scripts\python -m phonecast`.
3. Alternatif manual:

   ```bat
   cd /d tools\phone-cast
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements-dev.txt
   .venv\Scripts\python -m phonecast
   ```

Jika `adb` tidak ditemukan, PhoneCast menampilkan pesan panduan dan keluar.

## Cara pakai

1. Sambungkan HP dengan kabel data, buka kunci layar HP, dan setujui dialog
   **Allow USB debugging** di HP.
2. Jalankan `run.bat`. Jendela utama **PhoneCast** muncul.
3. Pilih perangkat di dropdown (format `Model (serial)`). Klik **Muat ulang**
   jika HP baru dicolokkan. Label status di sampingnya menunjukkan
   `Terhubung`, `Unauthorized`, atau `Tidak ada perangkat`.
4. Atur sumber yang diinginkan:
   - **Layar**: centang **Aktifkan layar**, pilih Resolusi (`720p`, `1080p`,
     `1440p`, `Asli`), FPS (`30`, `60`), Bitrate (`8`–`20 Mbps`), dan
     **Audio internal** bila ingin suara HP ikut tertangkap.
   - **Kamera**: centang **Aktifkan kamera**, pilih Lensa (`Belakang`/`Depan`),
     Resolusi (`Auto`, `720p`, `1080p`, `1440p`), FPS (`30`, `60`), Rotasi
     (`0°`/`90°`/`180°`/`270°`), dan Bitrate (`4`/`8`/`12 Mbps`).
5. Mencentang kotak sumber langsung memulai sesi; menghapus centang
   menghentikannya. Tombol **Mulai** memulai semua sumber yang dicentang,
   **Berhenti** menghentikan sumber yang sedang berjalan, dan **Coba lagi**
   muncul saat ada sumber yang gagal (hanya me-restart sumber yang error).
6. Setiap sumber yang berjalan membuka jendela preview terpisah:
   `PhoneCast — Layar` dan `PhoneCast — Kamera`. Menutup jendela preview
   menghentikan sumber tersebut; sumber bisa dimulai lagi dari jendela utama.
7. Perubahan setelan saat sumber aktif langsung diterapkan dengan me-restart
   sesi sumber itu saja (±1–2 detik); sesi lain tidak terganggu. Perubahan
   **Rotasi** kamera diterapkan langsung tanpa restart.
8. Pengaturan disimpan per perangkat (berdasarkan serial adb) di
   `%APPDATA%\PhoneCast\settings.json` dan dimuat kembali saat perangkat
   dipilih.

## Setup OBS Studio

Gunakan OBS Studio (mis. versi 30.1+ / 33.x) di PC yang sama.

### Video (Window Capture)

1. Di OBS, tambahkan source **Window Capture**.
2. Pilih jendela `PhoneCast — Layar` (atau `PhoneCast — Kamera`).
3. Aktifkan opsi **Client Area** agar title bar dan border jendela tidak ikut
   tertangkap — hanya area video + bar hitam.
4. Jika hasilnya hitam, ganti **Capture Method** (mis. Windows 10 1903+ /
   Windows Graphics Capture ↔ BitBlt/DXGI). Jendela preview tidak memiliki
   toolbar atau menu sehingga area client bersih.
5. Ulangi untuk sumber kedua dengan Window Capture terpisah bila ingin layar
   dan kamera tampil bersamaan.

### Audio

Pilih salah satu:

- **Application Audio Capture** (disarankan): tambahkan source Application
  Audio Capture lalu pilih target `python.exe` (proses PhoneCast).
- **Capture Audio di Window Capture** (OBS 30.1+): pada source Window Capture
  `PhoneCast — Layar`, aktifkan opsi **Capture Audio**.
- **Fallback VB-Cable**: set perangkat output default Windows ke VB-Cable
  (atau arahkan audio PhoneCast ke VB-Cable) lalu tambahkan source **Audio
  Output Capture** di OBS. Cocok bila Application Audio Capture tidak tersedia.

Matikan **Desktop Audio** global di OBS saat memakai salah satu cara di atas
agar suara tidak tertangkap dua kali (echo).

Catatan: audio internal hanya dikirim oleh sesi **Layar**; sesi Kamera selalu
tanpa audio.

## Catatan dan keterbatasan

- Saat **Audio internal** aktif, suara hanya keluar di PC; speaker HP menjadi
  senyap selama capture (perilaku `audio_source=output` / REMOTE_SUBMIX yang
  memang diinginkan untuk streaming).
- Layar HP tetap menyala selama sesi layar berjalan (`stay_awake=true`); HP
  menjadi lebih hangat / baterai lebih cepat habis saat streaming lama.
- Konten dengan `FLAG_SECURE` (mis. aplikasi banking, DRM/Netflix) tampil
  **hitam** di capture layar — batasan Android, bukan bug. Audio dari konten
  tertentu juga bisa senyap.
- Mengganti lensa, resolusi, fps, atau bitrate kamera saat aktif akan
  me-restart sesi kamera ±1–2 detik; sesi layar tidak terganggu. Rotasi tidak
  me-restart sesi.
- Di **Android 11**, layar HP harus sudah terbuka saat sesi layar dimulai
  (batasan scrcpy). Android 12+ tidak bermasalah.
- Kamera gagal jika sedang dipakai aplikasi lain; sebagian HP hanya
  mengizinkan satu stream kamera. Ukuran/fps yang tidak didukung HP akan
  menghasilkan pesan error — pilih **Auto** atau resolusi lebih rendah.
- Layar dan kamera berjalan sebagai dua sesi terpisah; HP kelas bawah bisa
  membatasi dua encoder bersamaan. Jika drop frame/berat, mulai satu sumber
  dulu atau turunkan resolusi/fps.
- Tidak ada sinkronisasi A/V berbasis PTS di v1; buffer audio kecil (±80–120
  ms). Bila perlu koreksi, gunakan **Sync Offset** di OBS.
- Layar terkunci: buka kunci HP sebelum memulai; `stay_awake` mencegah HP
  tidur selama terhubung USB.
- Hindari mengganti perangkat audio default Windows saat stream berjalan.

## Troubleshooting

| Gejala | Solusi |
| --- | --- |
| Dialog "adb tidak ditemukan" saat mulai | Pasang Android SDK platform-tools, tambahkan folder platform-tools ke `PATH`, atau set `ANDROID_HOME` / `ANDROID_SDK_ROOT` / `ADB`. Lokasi umum: `%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe`. |
| HP tidak muncul di dropdown / "Tidak ada perangkat" | Cek kabel data (bukan charge-only), ganti port USB langsung ke laptop, pasang driver USB OEM (Xiaomi/Google/Samsung dll.), lalu klik **Muat ulang**. Uji dengan `adb devices -l`. |
| Status `Unauthorized` | Buka kunci HP, setujui dialog "Allow USB debugging" (centang "Always allow"). Jika dialog tidak muncul: cabut-colok kabel atau matikan lalu nyalakan lagi USB debugging. |
| Status `offline` | Cabut-colok kabel atau `adb kill-server` lalu klik **Muat ulang**. |
| Window Capture hitam | Pastikan **Client Area** aktif dan ganti **Capture Method** (Windows 10 1903+ / BitBlt). Pastikan sumber sedang berjalan dan jendela preview tidak diminimalkan. |
| Suara tidak terdengar / tidak tertangkap OBS | Cek volume dan perangkat output default Windows; pastikan **Audio internal** dicentang; gunakan Application Audio Capture target `python.exe`, atau Capture Audio di Window Capture, atau fallback VB-Cable; matikan Desktop Audio. |
| Error Opus saat mulai audio | PhoneCast otomatis mencoba ulang sesi layar dengan `audio_codec=aac` bila encoder Opus di HP gagal. Jika masih gagal, cek pesan di label status Layar. |
| Sesi berhenti / "Server berhenti" | Sesi gagal ditampilkan di label status sumber; klik **Coba lagi**. Pastikan hanya ada satu versi `adb` yang berjalan (tutup tool lain yang me-restart adb server). |
| Layar HP tidak ikut mati / HP panas | Normal: `stay_awake` menjaga layar tetap menyala. Turunkan fps/resolusi atau hentikan sumber saat tidak dipakai. |
| Kamera error saat ganti lensa/resolusi | Tutup aplikasi lain yang memakai kamera; pilih resolusi **Auto** atau lebih rendah; coba lensa lain. |

## Lisensi

- `scrcpy-server` v5.2 di `vendor/scrcpy-server-v5.2` dikembangkan oleh
  Genymobile dan dilisensikan di bawah **Apache License 2.0** (lihat
  `vendor/LICENSE.scrcpy.txt`). PhoneCast hanya klien PC yang berkomunikasi
  dengan server resmi tersebut.
- PySide6 (Qt for Python) dilisensikan di bawah LGPLv3; PyAV/FFmpeg di bawah
  LGPL. Pemakaian pribadi aman; jika didistribusikan, sertakan lisensi/NOTICE
  yang berlaku.
