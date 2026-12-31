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
  - path yang disimpan di setelan (`adb_path` di `%APPDATA%\PhoneCast\settings.json`),
  - variabel lingkungan `ADB` (path lengkap `adb.exe`),
  - `ANDROID_HOME` / `ANDROID_SDK_ROOT` (`<root>\platform-tools\adb.exe`),
  - `%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe`,
  - `PATH`.
  Jika tetap tidak ditemukan, PhoneCast menawarkan dialog untuk memilih
  `adb.exe` secara manual dan menyimpan pilihannya ke setelan tersebut.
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
2. Jalankan `run.bat` sekali untuk menyiapkan `.venv` dan dependensi
   (jendela terminal hanya muncul sebentar; butuh internet pada run pertama).
   Setelah siap, PhoneCast langsung terbuka tanpa terminal.
3. **Menjalankan seperti aplikasi biasa (tanpa terminal):** klik dua kali
   `PhoneCast.vbs`. File ini menjalankan PhoneCast lewat `pythonw.exe` tanpa
   jendela terminal. Ingin ikon di Desktop? Klik dua kali
   `Buat-Pintasan-Desktop.vbs` sekali, lalu jalankan ikon **PhoneCast** di
   Desktop. (Jika `.venv` belum ada, `PhoneCast.vbs` otomatis menjalankan
   `run.bat` untuk setup terlebih dahulu.)
4. Alternatif manual (dengan terminal, berguna untuk melihat log):

   ```bat
   cd /d tools\phone-cast
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements-dev.txt
   .venv\Scripts\python -m phonecast
   ```

Jika `adb` tidak ditemukan, PhoneCast menampilkan panduan lalu membuka
pemilih file untuk memilih `adb.exe`. Pilihan yang valid disimpan ke setelan
dan langsung dipakai; jika dibatalkan, panduan ditampilkan lagi dan aplikasi
keluar.

## Cara pakai

1. Sambungkan HP dengan kabel data, buka kunci layar HP, dan setujui dialog
   **Allow USB debugging** di HP.
2. Jalankan `PhoneCast.vbs` (tanpa terminal) atau `run.bat`. Jendela utama
   **PhoneCast** muncul.
3. Pilih perangkat di dropdown (format `Model (serial)`). Klik **Muat ulang**
   jika HP baru dicolokkan. Label status di sampingnya menunjukkan
   `Terhubung`, `Unauthorized`, atau `Tidak ada perangkat`.
4. Atur sumber yang diinginkan:
   - **Layar**: centang **Aktifkan layar**, pilih Resolusi (`720p`, `1080p`,
     `1440p`, `Asli`), FPS (`30`, `60`), Bitrate (`8`–`20 Mbps`), dan
     **Audio internal** bila ingin suara HP ikut tertangkap.
   - **Kamera**: centang **Aktifkan kamera**, pilih Lensa (`Belakang`/`Depan`),
     Resolusi (`Auto`, `720p`, `1080p`, `1440p`), FPS (`30`, `60`), Rotasi
     (`Otomatis`/`0°`/`90°`/`180°`/`270°`), dan Bitrate (`4`/`8`/`12 Mbps`).
     Mode **Otomatis** (default) memutar gambar sesuai orientasi sensor kamera
     dan arah putaran fisik HP (dibaca dari akselerometer, jadi tetap
     mengikuti walau auto-rotate HP mati; jika HP tidur datar, orientasi
     terakhir dipertahankan). Gambar tegak saat HP dipegang portrait dan
     mengikuti saat HP diputar ke kiri/kanan/terbalik.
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
9. Tombol **Lokasi adb...** membuka pemilih file untuk mengganti `adb.exe`
   yang dipakai. Path disimpan ke setelan dan **berlaku setelah PhoneCast
   di-restart**.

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

### Kualitas gambar (resolusi)

OBS Window Capture mengambil gambar sebesar **ukuran jendela preview dalam
piksel**. Pilihan **Ukuran preview** di jendela utama mengatur hal ini:
- **Kecil** (40% layar), **Sedang** (60%, default), **Besar** (80% layar) —
  jendela tidak memenuhi layar dan bisa di-resize bebas.
- **1:1 (kualitas OBS)** — ukuran piksel asli video (memperhitungkan skala
  DPI Windows, mis. 125%), otomatis diperkecil bila tidak muat layar dan
  ukurannya dikunci. Contoh di layar 1920×1080@125%: kamera ~1831×1030 piksel
  fisik, layar landscape ~1900×855 piksel fisik; jendela hampir memenuhi
  layar. Di OBS gunakan **Windows Graphics Capture** (default OBS 33) dan
  **Client Area**, dan jangan minimize jendela preview.

Default **Sedang** menghasilkan tangkapan OBS sekitar 1151×648 piksel fisik
pada laptop 1920×1080@125% (cukup untuk streaming 720p). Pilih **Besar** atau
**1:1** saat butuh kualitas 1080p penuh di OBS.

Untuk hasil terbaik di OBS:
- **Layar**: pilih Resolusi `Asli` (atau `1440p`) dan Bitrate `24–32 Mbps`
  (sampai `48 Mbps` bila USB stabil).
- **Kamera**: pilih Resolusi `1080p`, `1440p`, atau `2160p (4K)` sesuai
  dukungan HP, dan Bitrate `16–24 Mbps`. Jika resolusi tidak didukung kamera,
  PhoneCast menampilkan error — pilih `Auto` atau resolusi lebih rendah.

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
- **Bluetooth A2DP**: jika HP sedang terhubung ke headset/speaker Bluetooth,
  audio media diarahkan ke Bluetooth sehingga tangkapan `audio_source=output`
  (REMOTE_SUBMIX) bisa senyap. Putuskan koneksi Bluetooth (atau alihkan output
  ke speaker HP) sebelum memulai Layar. Teramati di Xiaomi 14T Pro / HyperOS 3.
- Encoder layar mengirim frame saat isi layar berubah; layar yang benar-benar
  statis bisa menghasilkan fps rendah (normal). Video/animasi mencapai
  ~53–60 fps pada 1080p60.
- Saat sesi **Kamera** berjalan bersamaan dengan Layar, keduanya memakai
  encoder terpisah di HP; pada Xiaomi 14T Pro keduanya berjalan stabil
  (Layar ~52 fps, Kamera ~30 fps).
- Jendela preview menyesuaikan ukuran dan rasio otomatis saat layar HP
  berputar portrait ↔ landscape (juga saat rotasi kamera berubah). Pilihan
  **Ukuran preview** (Kecil/Sedang/Besar/1:1) disimpan global di setelan dan
  bisa diubah kapan saja; mode 1:1 mengikuti piksel asli frame (disesuaikan
  DPI Windows) dan otomatis diperkecil bila tidak muat layar.
- Layar HP tetap menyala selama sesi layar berjalan (`stay_awake=true`); HP
  menjadi lebih hangat / baterai lebih cepat habis saat streaming lama.
- Konten dengan `FLAG_SECURE` (mis. aplikasi banking, DRM/Netflix) tampil
  **hitam** di capture layar — batasan Android, bukan bug. Audio dari konten
  tertentu juga bisa senyap.
- Mengganti lensa, resolusi, fps, atau bitrate kamera saat aktif akan
  me-restart sesi kamera ±1–2 detik; sesi layar tidak terganggu. Rotasi
  (Otomatis maupun manual) tidak me-restart sesi. Mode Otomatis membaca
  akselerometer HP sehingga tidak bergantung pada setelan auto-rotate HP;
  bila sensor tidak tersedia, ia jatuh ke rotasi layar HP.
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
| Dialog "adb tidak ditemukan" saat mulai | Pasang Android SDK platform-tools lalu pilih `adb.exe` di dialog pemilih file yang muncul (pilihan disimpan ke setelan); atau gunakan tombol **Lokasi adb...** di jendela utama (berlaku setelah restart). Alternatif: tambahkan folder platform-tools ke `PATH` / set `ANDROID_HOME` / `ANDROID_SDK_ROOT` / `ADB`. Lokasi umum: `%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe`. |
| HP tidak muncul di dropdown / "Tidak ada perangkat" | Cek kabel data (bukan charge-only), ganti port USB langsung ke laptop, pasang driver USB OEM (Xiaomi/Google/Samsung dll.), lalu klik **Muat ulang**. Uji dengan `adb devices -l`. |
| Status `Unauthorized` | Buka kunci HP, setujui dialog "Allow USB debugging" (centang "Always allow"). Jika dialog tidak muncul: cabut-colok kabel atau matikan lalu nyalakan lagi USB debugging. |
| Status `offline` | Cabut-colok kabel atau `adb kill-server` lalu klik **Muat ulang**. |
| Window Capture hitam | Pastikan **Client Area** aktif dan ganti **Capture Method** (Windows 10 1903+ / BitBlt). Pastikan sumber sedang berjalan dan jendela preview tidak diminimalkan. |
| Suara tidak terdengar / tidak tertangkap OBS | Cek volume dan perangkat output default Windows; pastikan **Audio internal** dicentang; gunakan Application Audio Capture target `python.exe`, atau Capture Audio di Window Capture, atau fallback VB-Cable; matikan Desktop Audio. |
| Audio internal senyap padahal HP berbunyi | Jika HP terhubung ke perangkat Bluetooth A2DP, audio media diarahkan ke BT dan tidak tertangkap REMOTE_SUBMIX — putuskan Bluetooth atau alihkan output ke speaker HP. Konten DRM/FLAG_SECURE tertentu juga bisa tidak dapat ditangkap. |
| Error Opus saat mulai audio | PhoneCast otomatis mencoba ulang sesi layar dengan `audio_codec=aac` bila encoder Opus di HP gagal. Jika masih gagal, cek pesan di label status Layar. |
| Sesi berhenti / "Server berhenti" | Sesi gagal ditampilkan di label status sumber; klik **Coba lagi**. Pastikan hanya ada satu versi `adb` yang berjalan (tutup tool lain yang me-restart adb server). |
| Layar HP tidak ikut mati / HP panas | Normal: `stay_awake` menjaga layar tetap menyala. Turunkan fps/resolusi atau hentikan sumber saat tidak dipakai. |
| Kamera error saat ganti lensa/resolusi | Tutup aplikasi lain yang memakai kamera; pilih resolusi **Auto** atau lebih rendah; coba lensa lain. |

## Hasil verifikasi perangkat nyata

Diuji pada **Xiaomi 14T Pro (2407FPN8EG), HyperOS 3, Android 16 (SDK 36)** via
USB, Windows 11, Python 3.14.2, PyAV 19.1.0, PySide6 6.12.1,
`scrcpy-server` v5.2. OBS Studio 33.0.3 terpasang; verifikasi visual/OBS
(Window Capture + audio) tetap dilakukan manual.

- **Layar default** (1080p, 60 fps, 16 Mbps, audio Opus aktif): frame
  `862x1920` (portrait, `max_size=1920`), ~53 fps saat layar beranimasi
  (layar statis lebih rendah). PCM 48 kHz s16 stereo ±192 KB/s; non-senyap
  saat ada audio diputar di HP (7 dtk: 418 chunk, 290 non-nol, max |sample|
  5054, RMS 1229).
- **Decode audio nyata**: stream Opus dan AAC sama-sama ter-decode ke PCM
  non-senyap (Opus: 340/403 chunk non-nol, max 17871; AAC: 325/332 chunk
  non-nol, max 16723, ±193 KB/s).
- **Kamera** belakang & depan (1080p, 30 fps, 8 Mbps): `1920x1080`,
  ~30 fps masing-masing.
- **Layar + Kamera bersamaan** (10 dtk, layar beranimasi): Layar ~52,5 fps,
  Kamera ~30 fps; audio hanya dari Layar. Proses klien (termasuk harness
  decode) memakai ~0,80 core (≈6,7% dari 12 logical CPU mesin), peak working
  set ~102 MB, working set ~81 MB — di bawah target RAM 300 MB; target CPU
  ≤20% mesin terpenuhi.
- **Cleanup**: setelah setiap sesi dihentikan, `adb reverse --list` tidak
  berisi entri `scrcpy_` dan `adb shell ps -A` tidak menyisakan proses
  `scrcpy`/`app_process`.
- **Smoke test GUI**: jendela `PhoneCast` muncul, responsif, ~93 MB working
  set, tertutup bersih tanpa error.
- **Perbaikan dari E2E**: ID codec AAC scrcpy (`0x00616163`, byte NUL di
  depan) sebelumnya ditolak sebagai codec tidak dikenal; kini dipetakan
  dengan benar dan stream AAC nyata terverifikasi end-to-end di perangkat
  nyata. Jalur retry otomatis Opus→AAC diverifikasi oleh unit test (tidak
  diuji ulang pada perangkat nyata).

## Lisensi

- `scrcpy-server` v5.2 di `vendor/scrcpy-server-v5.2` dikembangkan oleh
  Genymobile dan dilisensikan di bawah **Apache License 2.0** (lihat
  `vendor/LICENSE.scrcpy.txt`). PhoneCast hanya klien PC yang berkomunikasi
  dengan server resmi tersebut.
- PySide6 (Qt for Python) dilisensikan di bawah LGPLv3; PyAV/FFmpeg di bawah
  LGPL. Pemakaian pribadi aman; jika didistribusikan, sertakan lisensi/NOTICE
  yang berlaku.
