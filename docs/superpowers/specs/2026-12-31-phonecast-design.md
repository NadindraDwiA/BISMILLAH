# PhoneCast — Design Doc

Tanggal: 2026-12-31
Status: disetujui 2026-12-31 (HP target: Xiaomi 14T Pro, HyperOS 3)

## 1. Intent dan kenapa

Mengganti capture card Elgato untuk live streaming / recording lewat OBS:
menampilkan layar HP (kualitas setara atau lebih baik dari Elgato, via USB),
audio internal HP, dan kamera HP (bisa ganti lensa depan/belakang) — semuanya
dari satu tool ringan di laptop Windows.

Kebutuhan yang sudah dikonfirmasi pemilik produk:
- Tujuan utama: live streaming / recording di OBS.
- Audio internal wajib ada.
- Kamera HP harus bisa dipakai di laptop, bisa ganti kamera belakang/depan.
- Setting lain mengikuti rekomendasi builder.

Opsi yang dipilih: **Opsi 2** — aplikasi desktop sendiri di atas `scrcpy-server`
(engine HP tetap milik scrcpy, PC client dibuat sendiri).

## 2. Goals (v1)

- Satu aplikasi desktop Windows untuk mengelola stream HP via USB (adb).
- Layar HP: H.264 dari hardware encoder HP, hingga 1080p60, bitrate dapat
  diatur sampai 20 Mbps, latensi rendah.
- Audio internal (Android 11+): diputar ke perangkat audio default PC sehingga
  bisa ditangkap OBS lewat Application Audio Capture / Desktop Audio.
- Kamera HP: lensa depan atau belakang, resolusi dan fps dapat dipilih;
  ganti lensa dari UI tanpa menyentuh HP.
- Layar dan kamera dapat aktif bersamaan sebagai dua stream terpisah, masing-
  masing dengan jendela preview sendiri agar mudah diambil OBS (Window Capture).
- Mengingat pengaturan terakhir; mulai/berhenti stream dengan satu tombol.

## 3. Non-goals (v1)

- Virtual camera system-wide (DirectShow / Media Foundation) — fase 2.
- Koneksi Wi-Fi, kontrol sentuh/keyboard HP dari PC, multi-HP, iOS.
- PiP layar+kamera dalam satu jendela (keduanya jendela terpisah; komposisi
  dilakukan di OBS).
- Rekaman in-app (recording & streaming dilakukan OBS).
- Audio mikrofon, 4K/HDR.

## 4. Anti-goals

- Tidak perlu install aplikasi di HP, tidak perlu root, tidak mengubah setelan
  HP secara permanen.
- Tidak memakai Electron / decoder software berat yang membebani PC. Target
  CPU PC rendah dan RAM wajar.
- Tidak menulis ulang encoder di HP; kualitas video mengandalkan MediaCodec HP
  lewat `scrcpy-server` resmi.

## 5. Constraints dan prasyarat

- Windows 10/11 64-bit.
- Python 3.14 (sudah terpasang di mesin ini), PySide6 6.12.1, PyAV 19.1.0
  (wheel Windows tersedia untuk Python 3.14 saat pengecekan).
- `adb` dari Android SDK (`%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe`);
  kabel USB data.
- HP Android 11+ untuk audio internal, Android 12+ untuk mirroring kamera
  (batasan scrcpy). Tipe dan versi Android HP belum dikonfirmasi; tool harus
  menampilkan peringatan yang jelas bila tidak didukung.
- `scrcpy-server` v5.2 resmi (Apache-2.0, 717 KB) di-vendor di repo; versi
  client dan server harus sama persis.
- Toolchain C++/C# tidak terpasang di mesin ini; Python dipilih sebagai stack.

## 6. Pendekatan yang dipertimbangkan

1. **Rakit scrcpy + OBS** — cepat, tanpa coding, tapi bukan satu tool, ganti
   lensa tidak mulus, tidak ada kontrol terpadu.
2. **Aplikasi desktop di atas `scrcpy-server`** (dipilih) — engine HP milik
   scrcpy yang sudah terbukti; PC client mengurus UI, kontrol, decode, audio.
   Effort menengah, hasil satu tool.
3. **App Android sendiri + klien PC** — kontrol penuh tapi effort besar,
   izin MediaProjection tiap sesi, AudioPlaybackCapture bisa diblokir app
   tertentu, dan menulis ulang yang sudah dipecahkan scrcpy.

Keputusan stack (dipanggil builder): Python 3.14 + PySide6 (UI) + PyAV
(decode video/audio). Alasan: wheel tersedia, toolchain lain tidak ada, dan
decode software H.264 1080p60 di i7-9750H tergolong ringan.

## 7. Desain

### 7.1 Arsitektur

```
MainWindow (kontrol) ──┬── Session "Layar"  ──> PreviewWindow "PhoneCast — Layar"
                       │      ├─ adb reverse tunnel + server (video_source=display)
                       │      ├─ VideoPipeline (H.264 -> QImage -> widget)
                       │      └─ AudioPipeline (Opus -> PCM -> QAudioSink)
                       └── Session "Kamera" ──> PreviewWindow "PhoneCast — Kamera"
                              ├─ adb reverse tunnel + server (video_source=camera)
                              └─ VideoPipeline
```

Modul:

- `adb.py` — cari `adb` (PATH, lokasi Android SDK, atau path di setelan),
  `adb devices -l`, `adb shell getprop`, push server, `adb reverse`,
  launch/kill server.
- `protocol.py` — pembaca stream: codec id (`u32`), session packet video
  (12 byte, flag bit-31 = 1; lebar & tinggi), frame header 12 byte
  (flag media/config/keyframe, PTS 61-bit, ukuran `u32`).
- `session.py` — satu sesi scrcpy (layar atau kamera): `scid` acak 31-bit,
  port lokal bebas, `adb reverse localabstract:scrcpy_<scid> tcp:<port>`,
  listen TCP, launch server, buka socket video (+ audio untuk layar), thread
  baca & decode, restart/stop.
- `video.py` / `audio.py` — decoder PyAV dan output Qt.
- `settings.py` — setelan tersimpan (JSON di `%APPDATA%\PhoneCast\settings.json`).
- `ui/main_window.py`, `ui/preview_window.py`.

Alur koneksi:

1. `adb push vendor/scrcpy-server-v5.2 /data/local/tmp/phonecast-scrcpy-server-v5.2.jar`
   (dicek ukuran/hash; cukup sekali per perangkat per versi).
2. Untuk tiap sesi: buat `scid` acak; server listen di port lokal;
   `adb reverse localabstract:scrcpy_<scid> tcp:<port>`;
   `adb shell CLASSPATH=/data/local/tmp/phonecast-scrcpy-server-v5.2.jar app_process / com.genymobile.scrcpy.Server 5.2 scid=<scid> log_level=warn tunnel_forward=false ...`
3. Argumen server (nama kunci sesuai `Options.java` v5.2):
   - Layar: `video=true audio=<on/off> control=false video_source=display
     audio_source=output max_size=<N> max_fps=<N> video_bit_rate=<bps>
     video_codec=h264 audio_codec=opus audio_bit_rate=192000 stay_awake=true
     cleanup=true`
   - Kamera: `video=true audio=false control=false video_source=camera
     camera_facing=front|back camera_size=<WxH> camera_fps=<N>
     video_bit_rate=<bps> video_codec=h264 cleanup=true`
     (jika resolusi "Auto": pakai `max_size=<N>` dan jangan kirim `camera_size`,
     karena keduanya tidak boleh bersamaan).
4. Audio hanya dikirim oleh sesi Layar; sesi Kamera selalu `audio=false`.
5. Socket dibaca berurutan sesuai `doc/develop.md` scrcpy:
   - Video: codec id → session packet (saat mulai / rotasi) → frame header +
     payload. Config packet (SPS/PPS) disimpan, bukan di-decode sebagai frame.
   - Audio: codec id → frame header + payload (tanpa session packet).
6. Decode video: `av.CodecContext.create("h264", "r")`; config + frame packet
   dimasukkan; hanya frame terbaru yang dirender (frame lama dibuang saat UI
   sibuk) untuk menjaga latensi.
7. Render: `QImage` RGB32 → widget preview, aspect ratio dipertahankan, latar
   hitam, judul jendela tetap.
8. Audio: Opus → `av.AudioResampler` ke s16 48 kHz stereo → `QAudioSink`
   dengan buffer ±120 ms ke perangkat output default.
   - `audio_source=output` (REMOTE_SUBMIX) mengambil seluruh output audio HP
     dan mematikan suara di speaker HP selama capture; audio hanya terdengar
     di PC. Ini perilaku yang diinginkan untuk streaming.
   - Android 11: layar HP harus sudah terbuka saat sesi dimulai (batasan
     scrcpy); Android 12+ tidak bermasalah.
   - Jika HP tidak punya encoder Opus (`Failed to initialize audio/opus`),
     sesi Layar otomatis dicoba ulang dengan `audio_codec=aac`.
9. Dua sesi bisa berjalan bersamaan karena `scid` berbeda; masing-masing
   punya socket dan jendela preview sendiri. Ganti lensa/resolusi kamera hanya
   me-restart sesi Kamera; sesi Layar tidak terganggu.

### 7.2 UI

```
┌ PhoneCast ────────────────────────────────────────────────────┐
│ HP: [Pixel 7 — Android 15 ▾]   [Muat ulang]   ● Terhubung     │
│                                                               │
│ [✓] Layar                                                     │
│     Resolusi [1080p ▾]  FPS [60 ▾]  Bitrate [16 Mbps ▾]       │
│     Audio internal [✓]                                        │
│                                                               │
│ [✓] Kamera                                                    │
│     Lensa [Belakang ▾]  Resolusi [1080p ▾]  FPS [30 ▾]        │
│     Rotasi [0° ▾]  Bitrate [8 Mbps ▾]                         │
│                                                               │
│ [ Mulai ]  [ Berhenti ]        Status: Menunggu               │
└───────────────────────────────────────────────────────────────┘
```

Setting default (rekomendasi):
- Layar: 1080p, 60 fps, 16 Mbps, audio internal aktif.
- Kamera: lensa belakang, 1080p, 30 fps, 8 Mbps, rotasi 0° (landscape,
  standar webcam; orientasi sensor kamera berbeda-beda per HP sehingga
  rotasi 0/90/180/270 diterapkan di sisi PC tanpa restart sesi).
- Pilihan layar: 720p / 1080p / 1440p / Asli; fps 30 / 60;
  bitrate 8 / 12 / 16 / 20 Mbps.
- Pilihan kamera: Auto / 720p / 1080p / 1440p; fps 30 / 60; bitrate 4 / 8 / 12 Mbps.

Arti preset (dipanggil builder):
- Layar memakai `max_size` = batas sisi terpanjang: 720p → 1280,
  1080p → 1920, 1440p → 2560, Asli → 0 (tanpa batas). HP portrait
  1080×2400 dengan preset 1080p menjadi 864×1920; nilai di atas resolusi
  native otomatis dibatasi oleh scrcpy.
- Kamera: Auto → `max_size=1920`; 720p → `camera_size=1280x720`;
  1080p → `camera_size=1920x1080`; 1440p → `camera_size=2560x1440`.
  Ukuran eksplisit yang tidak didukung HP membuat server error → pesan
  jelas dan saran pilih Auto / resolusi lebih rendah.

### 7.3 Struktur file

```
tools/phone-cast/
  README.md
  requirements.txt
  run.bat
  vendor/scrcpy-server-v5.2
  vendor/LICENSE.scrcpy.txt
  phonecast/
    __main__.py
    adb.py
    protocol.py
    session.py
    video.py
    audio.py
    settings.py
    ui/main_window.py
    ui/preview_window.py
  tests/test_protocol.py
  tests/test_settings.py
```

### 7.4 Penanganan error

- `adb` tidak ditemukan → pesan + kolom path adb di setelan.
- Tidak ada perangkat / status `unauthorized` → status di UI.
- Android < 12 → opsi kamera dinonaktifkan dengan alasan; Android < 11 →
  audio internal dinonaktifkan dengan alasan.
- Server keluar / stream putus → sesi dihentikan, pesan error ditampilkan
  (termasuk stderr server), tombol coba lagi.
- Kamera sedang dipakai app lain → pesan error yang jelas dari server.
- Stop/exit: kill proses server, hapus `adb reverse`, tutup socket;
  `cleanup=true` membiarkan server membersihkan file sementaranya.

### 7.5 Testing dan target

- Unit test: parsing codec id, session packet, frame header dengan paket
  sintetis; round-trip setelan.
- Uji manual end-to-end di HP: layar + audio tertangkap OBS; kamera depan/
  belakang; layar + kamera bersamaan; ganti lensa saat berjalan; stop/exit
  bersih.
- Target performa: CPU PC ≤ ~20% untuk layar 1080p60 + kamera 1080p30,
  RAM ≤ ~300 MB, latensi preview < 200 ms via USB.

### 7.6 Risiko dan asumsi

- Dual server (layar + kamera) pada HP vendor tertentu bisa bentrok; akan
  diverifikasi saat implementasi. Fallback: hanya satu sumber aktif dalam satu
  waktu (UI tetap sama, mulai sumber lain menghentikan yang lama).
- Audio internal bisa senyap untuk aplikasi yang memblokir playback capture.
- Encoder HP bisa menolak resolusi/fps tertentu; pesan error mengarahkan ke
  pilihan lebih rendah / Auto.
- Versi Android HP belum diketahui — menjadi prasyarat yang dicek tool.

### 7.7 Keputusan perilaku (dipanggil builder)

- **Perubahan setelan saat stream berjalan:** perubahan pada sumber yang
  sedang aktif (resolusi, fps, bitrate, lensa, audio on/off) langsung
  diterapkan dengan me-restart sesi itu saja (±1–2 detik); sesi lain tidak
  terganggu. Menghapus centang sumber = menghentikan sesi; mencentang =
  memulai.
- **Kegagalan sebagian:** sesi Layar dan Kamera independen. Jika satu gagal,
  hanya sesi itu yang berhenti dan errornya tampil di panel sumber tersebut;
  sesi lain tetap jalan. Tombol "Coba lagi" hanya me-restart sesi yang gagal.
- **Jendela preview untuk OBS:** area client bersih tanpa toolbar (hanya
  video + bar hitam), resizable dengan aspect ratio tetap, judul tetap
  "PhoneCast — Layar" / "PhoneCast — Kamera". OBS mengambil lewat Window
  Capture (area client, tanpa title bar). Menutup jendela preview =
  menghentikan sesi sumber itu; bisa dimulai lagi dari jendela utama.
- **Sinkronisasi audio-video:** pipeline video dan audio independen; buffer
  audio dijaga kecil (±80–120 ms), video tanpa buffer. Selisih A/V target
  < ~100 ms; tidak ada sinkronisasi berbasis PTS di v1. Bila perlu koreksi,
  pakai Sync Offset di OBS. (Bicara/streaming normal masih nyaman; delay
  video yang bisa diatur masuk fase berikutnya.)
- **Dukungan versi Android:** Layar API ≥ 21 (batas scrcpy; praktis semua
  HP), audio internal API ≥ 30, kamera API ≥ 31. Di bawah itu opsi terkait
  dinonaktifkan dengan alasan yang terlihat di UI.
- **Setelan per perangkat:** disimpan per serial adb (`devices[serial]`);
  HP baru memakai default global. Ganti HP di dropdown memuat setelan
  masing-masing.
- **Layar HP:** `stay_awake=true` agar HP tidak tidur selama sesi (kontrol
  layar tidak dipakai di v1). Layar HP tetap menyala; konsekuensinya HP lebih
  hangat / baterai lebih cepat habis selama streaming panjang. Opsi mematikan
  layar HP masuk fase berikutnya.

## 8. Faktor eksternal yang memengaruhi jalan-tidaknya tool

### 8.1 Lingkungan yang sudah diverifikasi

- Windows 11 Home build 26300 → Window Graphics Capture, Application Audio
  Capture, dan OBS Studio 33.0.3 tersedia.
- Python 3.14.2 64-bit; wheel PySide6 6.12.1 (`cp310-abi3`) dan PyAV 19.1.0
  (`cp312-abi3`) tersedia untuk Windows → aman di Python 3.14 (tidak perlu
  turun versi).
- `adb` 1.0.41 ada di `%LOCALAPPDATA%\Android\Sdk\platform-tools`.
- `scrcpy-server` v5.2 resmi (717 KB) tersedia di GitHub; saat di-vendor,
  SHA256 dicocokkan dengan `SHA256SUMS.txt` rilis.

### 8.2 HP (paling menentukan)

- **Versi Android**: layar API ≥ 21; audio internal API ≥ 30 (Android 11
  wajib layar terbuka saat mulai; Android ≤ 10 tidak bisa); kamera API ≥ 31.
  Tool membaca `ro.build.version.sdk` dan menonaktifkan opsi yang tidak
  didukung dengan alasan.
- **USB debugging & izin**: popup "Allow USB debugging" harus disetujui;
  status `unauthorized` ditampilkan jelas. Kabel harus kabel data (bukan
  charge-only), sebaiknya langsung ke port laptop (bukan hub).
- **Driver USB Windows**: Pixel memakai Google USB Driver; Samsung/Xiaomi/
  Oppo dll. driver OEM masing-masing. Jika `adb devices` kosong, tool
  menampilkan panduan singkat.
- **Konten terproteksi**: aplikasi dengan `FLAG_SECURE` (mobile banking,
  DRM/Netflix) tampil hitam di capture layar — batasan Android, bukan bug.
  Audio dari konten tertentu juga bisa senyap.
- **Audio internal mematikan speaker HP**: karena `audio_source=output`
  memakai REMOTE_SUBMIX, suara hanya keluar di PC selama capture. Itu
  perilaku yang diinginkan untuk streaming; jika HP harus tetap bersuara,
  opsi `playback` (Android 13+, app bisa opt-out) dipertimbangkan di fase
  berikutnya.
- **Kamera**: gagal jika kamera sedang dipakai app lain; sebagian HP hanya
  mengizinkan satu stream kamera; ukuran/fps yang dideklarasikan belum tentu
  didukung → error jelas + saran Auto/resolusi lebih rendah; orientasi
  sensor umumnya landscape dan berbeda antar HP → kontrol Rotasi; kamera
  depan punya FOV/resolusi berbeda; panggilan masuk bisa merebut kamera.
- **Dua encoder bersamaan**: layar 1080p60 + kamera 1080p30 bisa ditolak atau
  drop frame di SoC lama/HP panas. Fallback: mulai satu sumber dulu atau
  turunkan fps/resolusi. Streaming lama dengan layar menyala membuat HP
  hangat dan pengisian dari laptop bisa lambat.
- **Layar terkunci**: buka kunci HP sebelum mulai; `stay_awake=true` mencegah
  HP tidur selama terhubung USB.

### 8.3 PC Windows

- **OBS**: Window Capture pastikan **Client Area** aktif agar title bar tidak
  ikut; jika hasil hitam, ganti Capture Method (Windows 10 1903+ / BitBlt).
  Audio bisa diambil lewat Application Audio Capture (target `python.exe`)
  atau opsi Capture Audio di Window Capture (OBS 30.1+); jika tidak
  terdeteksi, fallback VB-Cable.
- **Perangkat audio default**: `QAudioSink` mengikuti output default
  (speaker/headset/Bluetooth); OBS tetap bisa menangkap lewat Application
  Audio Capture. Hindari mengganti perangkat audio saat stream berjalan.
- **adb**: pakai satu versi adb (SDK). Jika Android Studio/alat lain
  me-restart atau mengganti versi adb server, sesi bisa putus → tool
  menampilkan error dan tombol Coba lagi. Matikan USB selective suspend /
  power saving port USB dan cegah PC tidur saat streaming.
- **Firewall/VPN/antivirus**: koneksi hanya localhost (`adb reverse`), umumnya
  tidak memicu firewall; antivirus memindai adb/python adalah hal wajar.
- **Beban PC**: target CPU ≤ ~20% dan RAM ≤ ~300 MB (decode software di
  i7-9750H). Jika ternyata kurang, decode hardware D3D11VA jadi opsi
  berikutnya.

### 8.4 Distribusi dan lisensi (jika nanti dibagikan)

- v1 dijalankan dari source: venv + `run.bat`; instalasi pertama butuh
  internet (requirements dipin).
- Membungkus jadi `.exe` (PyInstaller) membuat ukuran besar, rawan false
  positive antivirus/SmartScreen, butuh VC runtime dan code signing.
- Lisensi: scrcpy Apache-2.0 (sertakan lisensi/NOTICE), PySide6 LGPLv3
  (pemakaian dinamis), PyAV/FFmpeg LGPL. Pemakaian pribadi aman.

## 9. Fase berikutnya (di luar v1)

Virtual camera system-wide, Wi-Fi, kontrol HP dari PC, rekam in-app,
komposisi PiP dalam satu jendela, audio mic, opsi audio `playback`
(HP tetap bersuara), `hwdec` D3D11VA.
