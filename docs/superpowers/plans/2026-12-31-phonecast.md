# PhoneCast Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a lightweight Windows desktop app that streams a Xiaomi 14T Pro screen + internal audio + front/back camera over USB into OBS-friendly windows, using the official scrcpy-server as the phone-side engine.

**Architecture:** Python 3.14 + PySide6 + PyAV client. `adb` pushes/launches the vendored `scrcpy-server` v5.2; each source (Layar / Kamera) runs its own session with its own reverse tunnel, socket pair, decoder, and preview window. A plain-Python controller owns session lifecycle, restarts, error isolation, and settings; Qt only renders.

**Tech Stack:** Python 3.14.2, PySide6 6.12.1, PyAV 19.1.0, numpy, pytest; adb 1.0.41 (Android SDK platform-tools); scrcpy-server v5.2 (Apache-2.0, vendored); OBS Studio 33 for capture.

**Spec:** `docs/superpowers/specs/2026-12-31-phonecast-design.md`

## Global Constraints

- Project lives in `tools/phone-cast/` (self-contained subproject inside this repo). Design/plan docs stay in `docs/superpowers/`.
- Target OS: Windows 11 (verified build 26300). Phone: Xiaomi 14T Pro, HyperOS 3 (Android 16, API 36) → layar, audio internal, kamera didukung; `control=false` sehingga opsi Xiaomi "USB debugging (Security settings)" tidak diperlukan.
- Server: `scrcpy-server` v5.2 resmi, di-vendor di `tools/phone-cast/vendor/scrcpy-server-v5.2`, SHA256 dicocokkan dengan `SHA256SUMS.txt` rilis, lisensi Apache-2.0 disertakan. Client version string wajib `"5.2"` (server menolak versi beda).
- Server args: `control=false`, `send_device_meta=false` (client memakai reverse tunnel `adb reverse localabstract:scrcpy_<scid8hex> tcp:<port>`), `cleanup=true`; display: `audio_source=output`, `video_codec=h264`, `audio_codec=opus` (fallback `aac`), `audio_bit_rate=192000`, `stay_awake=true`; camera: `audio=false`, `camera_facing=front|back`, `camera_fps`, `camera_size` XOR `max_size` (never both), `video_codec=h264`.
- Protocol constants: codec id = BE u32 ASCII; `0` = stream explicitly disabled (audio → keep video), `1` = config error; session header MSB=1 (flag `1<<63`, `client_resized` = byte 3 bit 0, width BE u32 @4, height @8); media header 12 bytes = BE u64 `pts_flags` (`1<<62` config, `1<<61` keyframe, 61-bit PTS mask) + BE u32 size (1..64 MiB). H.264 config packet is prepended to every keyframe before decoding.
- Settings defaults: layar 1080p / 60 fps / 16 Mbps / audio internal ON; kamera belakang / 1080p / 30 fps / 8 Mbps / rotasi 0°. Screen presets `720p→1280`, `1080p→1920`, `1440p→2560`, `asli→0 (omit max_size)`. Camera presets `auto→max_size=1920`, `720p→1280x720`, `1080p→1920x1080`, `1440p→2560x1440`.
- Android gating: display SDK ≥ 21, internal audio SDK ≥ 30, camera SDK ≥ 31. Below that the related option is disabled in UI / rejected by controller with a message.
- Runtime behavior: changing a running source's settings restarts only that source (`±1–2 s`); one source failing does not stop the other; retry restarts the failed one only; closing a preview window stops its source; audio only from Layar; phone speaker is silent while `audio_source=output` is active; camera rotation (0/90/180/270) is applied client-side without restart.
- Git: stage/commit ONLY paths under `tools/phone-cast/` or `docs/superpowers/`. The repo has many unrelated dirty files — never `git add -A`, never `git add .`. Use `git add <exact files>` then `git commit -m "..." -- <exact files>`.
- All test commands run with cwd = `tools/phone-cast` using `.venv\Scripts\python -m pytest ... -v`.

## Review Focus

1. Audio socket disabled by the phone (codec id 0, e.g. Opus init failure or unsupported capture) must leave screen video running with no crash. Tested in Task 5 (`read_audio_loop` returns quietly on explicit disable) and Task 7 (state remains running).
2. Server never connects (wrong port/unauthorized/crash) must fail within `accept_timeout` with a clear message and clean up the process/tunnel, never hang forever. Tested in Task 6 (fake listener + fake adb timeout test).
3. Mid-stream rotation / encoder reset (second session packet) must reset the decoder and keep rendering instead of throwing or freezing. Tested in Task 5 (`read_video_loop` resets fake decoder on each session packet).
4. Long audio stall/overflow must not grow memory or latency unbounded; ring buffer drops oldest full frames and stays capped. Tested in Task 5 (`PcmRingBuffer` overflow test).
5. Unsupported camera preset or OEM camera error must surface the server message in that source's state and must not stop the other running source. Tested in Task 7 (partial failure + retry isolation test).

---

### Task 1: Project scaffold, vendored server, and settings store

**Files:**
- Create: `tools/phone-cast/requirements.txt`
- Create: `tools/phone-cast/requirements-dev.txt`
- Create: `tools/phone-cast/phonecast/__init__.py`
- Create: `tools/phone-cast/phonecast/settings.py`
- Create: `tools/phone-cast/vendor/scrcpy-server-v5.2`, `vendor/SHA256SUMS.txt`, `vendor/LICENSE.scrcpy.txt`
- Test: `tools/phone-cast/tests/test_settings.py`

**Interfaces:**
- Produces: `ScreenSettings`, `CameraSettings`, `DeviceSettings`, `SettingsStore` in `phonecast/settings.py`; constants `SCREEN_RESOLUTIONS: dict[str, int]`, `CAMERA_RESOLUTIONS: dict[str, str | None]`.

- [ ] **Step 1: Create project files and pip requirements**

`requirements.txt`:
```
PySide6==6.12.1
av==19.1.0
numpy>=2.3
```
`requirements-dev.txt`:
```
-r requirements.txt
pytest>=8
```
Create empty `phonecast/__init__.py`.

- [ ] **Step 2: Vendor scrcpy-server v5.2 and verify hash**

In `tools/phone-cast` (PowerShell):
```powershell
New-Item -ItemType Directory -Force vendor | Out-Null
Invoke-WebRequest "https://github.com/Genymobile/scrcpy/releases/download/v5.2/scrcpy-server-v5.2" -OutFile "vendor/scrcpy-server-v5.2"
Invoke-WebRequest "https://github.com/Genymobile/scrcpy/releases/download/v5.2/SHA256SUMS.txt" -OutFile "vendor/SHA256SUMS.txt"
Invoke-WebRequest "https://raw.githubusercontent.com/Genymobile/scrcpy/v5.2/LICENSE" -OutFile "vendor/LICENSE.scrcpy.txt"
(Get-FileHash vendor/scrcpy-server-v5.2 -Algorithm SHA256).Hash.ToLower()
Select-String -Path vendor/SHA256SUMS.txt -Pattern "scrcpy-server-v5.2"
```
Expected: both hashes identical and file size 717 KB.

- [ ] **Step 3: Create venv and install dependencies**

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements-dev.txt
```
Expected: PySide6, av, numpy, pytest importable.

- [ ] **Step 4: Write failing settings tests** in `tests/test_settings.py`

```python
import json
from pathlib import Path
from phonecast.settings import (
    CameraSettings, DeviceSettings, ScreenSettings, SettingsStore,
    SCREEN_RESOLUTIONS, CAMERA_RESOLUTIONS,
)

def test_defaults():
    ds = DeviceSettings()
    assert ds.screen == ScreenSettings("1080p", 60, 16, True)
    assert ds.camera == CameraSettings("back", "1080p", 30, 8, 0)
    assert SCREEN_RESOLUTIONS == {"720p": 1280, "1080p": 1920, "1440p": 2560, "asli": 0}
    assert CAMERA_RESOLUTIONS == {"auto": None, "720p": "1280x720", "1080p": "1920x1080", "1440p": "2560x1440"}

def test_roundtrip_per_device(tmp_path: Path):
    store = SettingsStore(tmp_path / "settings.json")
    custom = DeviceSettings(screen=ScreenSettings("720p", 30, 8, False),
                            camera=CameraSettings("front", "720p", 60, 4, 90))
    store.save_device("SERIAL_A", custom)
    other = DeviceSettings(camera=CameraSettings("back", "auto", 30, 8, 180))
    store.save_device("SERIAL_B", other)
    store2 = SettingsStore(tmp_path / "settings.json")
    assert store2.get("SERIAL_A") == custom
    assert store2.get("SERIAL_B") == other
    assert store2.get("UNKNOWN") == DeviceSettings()

def test_corrupt_file_falls_back_to_defaults(tmp_path: Path):
    p = tmp_path / "settings.json"
    p.write_text("{not json", encoding="utf-8")
    assert SettingsStore(p).get("X") == DeviceSettings()

def test_invalid_fields_fall_back_per_field(tmp_path: Path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"version": 1, "devices": {"X": {
        "screen": {"resolution": "4320p", "fps": 60, "bitrate_mbps": 99, "audio": False},
        "camera": {"facing": "side", "resolution": "720p", "fps": 30, "bitrate_mbps": 8, "rotation": 45},
    }}}), encoding="utf-8")
    ds = SettingsStore(p).get("X")
    assert ds.screen == ScreenSettings(fps=60, audio=False)   # only invalid fields reset
    assert ds.camera == CameraSettings(resolution="720p")

def test_save_creates_parent_dir_and_valid_json(tmp_path: Path):
    target = tmp_path / "sub" / "settings.json"
    SettingsStore(target).save_device("X", DeviceSettings())
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["version"] == 1 and "X" in data["devices"]
```

Implement `get()` validation as: each dataclass field validated individually; invalid field → only that field's default.

- [ ] **Step 5: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests/test_settings.py -v`
Expected: FAIL `ModuleNotFoundError: phonecast.settings`.

- [ ] **Step 6: Implement `phonecast/settings.py`**

```python
@dataclass
class ScreenSettings:
    resolution: str = "1080p"
    fps: int = 60
    bitrate_mbps: int = 16
    audio: bool = True

@dataclass
class CameraSettings:
    facing: str = "back"        # "back" | "front"
    resolution: str = "1080p"   # keys of CAMERA_RESOLUTIONS
    fps: int = 30
    bitrate_mbps: int = 8
    rotation: int = 0           # 0 | 90 | 180 | 270

@dataclass
class DeviceSettings:
    screen: ScreenSettings = field(default_factory=ScreenSettings)
    camera: CameraSettings = field(default_factory=CameraSettings)

class SettingsStore:
    def __init__(self, path: Path) -> None: ...
    def get(self, serial: str) -> DeviceSettings: ...
    def save_device(self, serial: str, settings: DeviceSettings) -> None: ...
```
Validation sets (module constants): screen fps ∈ {30, 60}, bitrate_mbps ∈ {8, 12, 16, 20}, resolution ∈ SCREEN_RESOLUTIONS; camera facing ∈ {back, front}, resolution ∈ CAMERA_RESOLUTIONS, fps ∈ {30, 60}, bitrate_mbps ∈ {4, 8, 12}, rotation ∈ {0, 90, 180, 270}. `save_device` reads existing JSON (or base `{"version": 1, "devices": {}}`), updates one serial, writes `tmp` sibling then `Path.replace`. File format uses `dataclasses.asdict`.

- [ ] **Step 7: Run tests to verify pass**

Run: `.venv\Scripts\python -m pytest tests/test_settings.py -v` → all PASS.

- [ ] **Step 8: Commit**

```bash
git add tools/phone-cast/requirements.txt tools/phone-cast/requirements-dev.txt tools/phone-cast/phonecast/__init__.py tools/phone-cast/phonecast/settings.py tools/phone-cast/tests/test_settings.py tools/phone-cast/vendor/scrcpy-server-v5.2 tools/phone-cast/vendor/SHA256SUMS.txt tools/phone-cast/vendor/LICENSE.scrcpy.txt
git commit -m "feat(phonecast): scaffold project, vendor scrcpy-server v5.2, settings store"
```

---

### Task 2: scrcpy protocol parser and H.264 packet merger

**Files:**
- Create: `tools/phone-cast/phonecast/protocol.py`
- Test: `tools/phone-cast/tests/test_protocol.py`

**Interfaces:**
- Produces: `ProtocolError`, `StreamDisabledError(explicit: bool)`, `SessionInfo(width, height, client_resized)`, `MediaPacket(pts, keyframe, config, data)`, `read_codec_id(stream) -> str`, `iter_video_packets(stream) -> Iterator[SessionInfo | MediaPacket]`, `iter_audio_packets(stream) -> Iterator[MediaPacket]`, `H264PacketMerger.feed(packet) -> MediaPacket | None`, constants `MAX_PACKET_SIZE`, `PACKET_FLAG_SESSION`, `PACKET_FLAG_CONFIG`, `PACKET_FLAG_KEY_FRAME`.

- [ ] **Step 1: Write failing tests** in `tests/test_protocol.py`

```python
import io, struct, pytest
from phonecast.protocol import (
    ProtocolError, StreamDisabledError, SessionInfo, MediaPacket,
    read_codec_id, iter_video_packets, iter_audio_packets, H264PacketMerger,
)

def media_header(pts=0, size=0, config=False, key=False):
    flags = pts | (1 << 62 if config else 0) | (1 << 61 if key else 0)
    return struct.pack(">QI", flags, size)

def test_read_codec_id():
    assert read_codec_id(io.BytesIO(b"h264")) == "h264"
    assert read_codec_id(io.BytesIO(b"opus")) == "opus"

def test_read_codec_id_disabled_and_error():
    with pytest.raises(StreamDisabledError) as e:
        read_codec_id(io.BytesIO(b"\x00\x00\x00\x00"))
    assert e.value.explicit is True
    with pytest.raises(StreamDisabledError) as e:
        read_codec_id(io.BytesIO(b"\x00\x00\x00\x01"))
    assert e.value.explicit is False

def test_read_codec_id_bad_input():
    with pytest.raises(ProtocolError):
        read_codec_id(io.BytesIO(b"xx"))
    with pytest.raises(ProtocolError):
        read_codec_id(io.BytesIO(b"abcd"))  # unknown codec

def test_iter_video_session_then_media():
    data = struct.pack(">III", 0x80000001, 1920, 1080) + media_header(100, 3, key=True) + b"abc" + media_header(200, 2) + b"xy"
    items = list(iter_video_packets(io.BytesIO(data)))
    assert items[0] == SessionInfo(1920, 1080, True)
    assert items[1] == MediaPacket(100, True, False, b"abc")
    assert items[2] == MediaPacket(200, False, False, b"xy")

def test_iter_video_config_packet():
    data = media_header(0, 4, config=True) + b"sps!"
    assert list(iter_video_packets(io.BytesIO(data))) == [MediaPacket(0, False, True, b"sps!")]

def test_iter_video_rejects_bad_size():
    with pytest.raises(ProtocolError):
        list(iter_video_packets(io.BytesIO(media_header(0, 0))))
    with pytest.raises(ProtocolError):
        list(iter_video_packets(io.BytesIO(media_header(0, 64 * 1024 * 1024 + 1))))

def test_iter_video_truncated_payload():
    with pytest.raises(ProtocolError):
        list(iter_video_packets(io.BytesIO(media_header(0, 5) + b"ab")))

def test_iter_video_empty_eof_is_clean_end():
    assert list(iter_video_packets(io.BytesIO(b""))) == []

def test_iter_audio_packets():
    data = media_header(48, 2) + b"ok" + media_header(96, 1, config=True) + b"c"
    assert list(iter_audio_packets(io.BytesIO(data))) == [
        MediaPacket(48, False, False, b"ok"), MediaPacket(96, False, True, b"c")]

def test_iter_audio_rejects_session_header():
    with pytest.raises(ProtocolError):
        list(iter_audio_packets(io.BytesIO(struct.pack(">III", 0x80000000, 1920, 1080))))

def test_merger_prepends_config_to_keyframes_only():
    m = H264PacketMerger()
    assert m.feed(MediaPacket(0, False, True, b"CFG")) is None
    assert m.feed(MediaPacket(10, True, False, b"IDR")) == MediaPacket(10, True, False, b"CFGIDR")
    assert m.feed(MediaPacket(20, False, False, b"P")) == MediaPacket(20, False, False, b"P")
    assert m.feed(MediaPacket(0, False, True, b"CFG2")) is None
    assert m.feed(MediaPacket(30, True, False, b"IDR2")) == MediaPacket(30, True, False, b"CFG2IDR2")

def test_merger_keyframe_without_config():
    m = H264PacketMerger()
    assert m.feed(MediaPacket(5, True, False, b"IDR")) == MediaPacket(5, True, False, b"IDR")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests/test_protocol.py -v` → FAIL `ModuleNotFoundError`.

- [ ] **Step 3: Implement `phonecast/protocol.py`**

Dataclasses frozen. Helpers `_read_exact(stream, n) -> bytes` (raises `ProtocolError("truncated")` on short read, including zero-byte read when a full header/payload was expected) and `_read_header(stream) -> bytes | None` (returns `None` only on clean EOF at 0 bytes before any header byte). `read_codec_id`: 4 bytes → if first byte sequence int is 0 → `StreamDisabledError(True)`, 1 → `StreamDisabledError(False)`; known ids `{h264,h265,av1,vp8,vp9,opus,aac,flac,raw}` else `ProtocolError`. `iter_video_packets`: loop reading 12-byte header; if `header[0] & 0x80`: parse `client_resized = bool(header[3] & 1)`, width/height BE u32, yield `SessionInfo`; else parse media header (flags bits as in Global Constraints), validate `1 <= size <= MAX_PACKET_SIZE`, read payload, yield `MediaPacket`. `iter_audio_packets`: same media-header path, raise `ProtocolError` if MSB set. `H264PacketMerger.feed`: config → store `data`, return None; keyframe and stored config → `dataclasses.replace(packet, data=config+packet.data)`; otherwise return packet unchanged.

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv\Scripts\python -m pytest tests/test_protocol.py -v` → all PASS.

- [ ] **Step 5: Commit**

```bash
git add tools/phone-cast/phonecast/protocol.py tools/phone-cast/tests/test_protocol.py
git commit -m "feat(phonecast): parse scrcpy video/audio stream protocol and merge H.264 config packets"
```

---

### Task 3: ADB wrapper and Android capability gating

**Files:**
- Create: `tools/phone-cast/phonecast/adb.py`
- Test: `tools/phone-cast/tests/test_adb.py`

**Interfaces:**
- Produces: `Device(serial, state, model)`, `Capabilities(sdk)` with properties `display`, `audio`, `camera`; `find_adb(configured=None) -> Path | None`; `supports_display(sdk)`, `supports_audio_capture(sdk)`, `supports_camera(sdk)`; `make_scid() -> int`; `socket_name(scid) -> str`; `AdbClient` with `list_devices()`, `get_sdk(serial)`, `ensure_server(serial, local_jar, device_path)`, `reverse(serial, device_socket, local_port)`, `remove_reverse(serial, device_socket)`, `start_server(serial, device_jar, version, args) -> subprocess.Popen`.

- [ ] **Step 1: Write failing tests** in `tests/test_adb.py`

```python
import subprocess
from pathlib import Path
from phonecast.adb import (
    AdbClient, Device, Capabilities, find_adb, supports_display,
    supports_audio_capture, supports_camera, make_scid, socket_name,
)

def fake_runner(outputs):
    calls = []
    def run(args, timeout=15.0):
        calls.append(args)
        out = outputs.pop(0) if outputs else ""
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")
    run.calls = calls
    return run

def test_capability_gates():
    assert supports_display(21) and not supports_display(20)
    assert supports_audio_capture(30) and not supports_audio_capture(29)
    assert supports_camera(31) and not supports_camera(30)
    c = Capabilities(36)
    assert c.display and c.audio and c.camera

def test_scid_and_socket_name():
    for _ in range(50):
        scid = make_scid()
        assert 0 <= scid < 2**31
    assert socket_name(0x1a2b) == "scrcpy_00001a2b"

def test_list_devices_parses():
    run = fake_runner([
        "List of devices attached\nR5CT123 device product:foo model:14T_Pro device:foo transport_id:1\nABC unauthorized usb:1-2\n"
    ])
    adb = AdbClient(Path("adb.exe"), runner=run)
    devices = adb.list_devices()
    assert devices == [Device("R5CT123", "device", "14T Pro"), Device("ABC", "unauthorized", "")]

def test_get_sdk():
    run = fake_runner(["36\n"])
    adb = AdbClient(Path("adb.exe"), runner=run)
    assert adb.get_sdk("SER") == 36
    assert run.calls[0] == ["C:\\fake\\adb.exe", "-s", "SER", "shell", "getprop", "ro.build.version.sdk"]

def test_ensure_server_pushes_when_size_differs(tmp_path: Path):
    local = tmp_path / "scrcpy-server-v5.2"
    local.write_bytes(b"x" * 10)
    run = fake_runner(["7\n"])  # remote size differs
    adb = AdbClient(Path("C:/fake/adb.exe"), runner=run)
    adb.ensure_server("SER", local, "/data/local/tmp/x.jar")
    assert run.calls[0] == ["C:\\fake\\adb.exe", "-s", "SER", "shell", "stat", "-c", "%s", "/data/local/tmp/x.jar"]
    assert run.calls[1] == ["C:\\fake\\adb.exe", "-s", "SER", "push", str(local), "/data/local/tmp/x.jar"]

def test_ensure_server_skips_push_when_size_matches(tmp_path: Path):
    local = tmp_path / "s.jar"; local.write_bytes(b"x" * 10)
    run = fake_runner(["10\n"])
    adb = AdbClient(Path("C:/fake/adb.exe"), runner=run)
    adb.ensure_server("SER", local, "/data/local/tmp/x.jar")
    assert len(run.calls) == 1

def test_reverse_commands():
    run = fake_runner(["", ""])
    adb = AdbClient(Path("C:/fake/adb.exe"), runner=run)
    adb.reverse("SER", "scrcpy_00001a2b", 5555)
    adb.remove_reverse("SER", "scrcpy_00001a2b")
    assert run.calls[0] == ["C:\\fake\\adb.exe", "-s", "SER", "reverse", "localabstract:scrcpy_00001a2b", "tcp:5555"]
    assert run.calls[1] == ["C:\\fake\\adb.exe", "-s", "SER", "reverse", "--remove", "localabstract:scrcpy_00001a2b"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests/test_adb.py -v` → FAIL `ModuleNotFoundError`.

- [ ] **Step 3: Implement `phonecast/adb.py`**

- `AdbClient.__init__(self, adb_path: Path, runner=None, popen=None)`; default runner uses `subprocess.run([str(adb_path), *args], capture_output=True, text=True, timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)`; non-zero exit raises `AdbError(RuntimeError)` with stderr stripped. Keep tests' expected `C:\\fake\\adb.exe` path literal: the client should pass `str(adb_path)` as first argv element (tests construct Windows paths on Windows, fine).
- `list_devices`: parse lines after header; skip blank/`* daemon`; split; serial=parts[0], state=parts[1]; model from token starting `model:` with `_` → space; non-`device` states keep empty model.
- `ensure_server`: `stat -c %s <device_path>`; if stdout strip != `str(local_jar.stat().st_size)` → `push local_jar device_path`. If stat fails (non-zero) treat as mismatch and push. (Catch `AdbError` for stat only.)
- `start_server`: build argv `[str(adb_path), "-s", serial, "shell", f"CLASSPATH={device_jar}", "app_process", "/", "com.genymobile.scrcpy.Server", version, *args]`; Popen with `stdout=PIPE, stderr=STDOUT, creationflags=CREATE_NO_WINDOW`, no shell. Default popen wraps `subprocess.Popen`.
- `find_adb`: check `configured`, env `ADB`, env `ANDROID_HOME`/`ANDROID_SDK_ROOT` + `platform-tools/adb.exe`, `%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe`, `shutil.which("adb")`; return first existing file or None.
- `Capabilities` properties use the module-level `supports_*` functions.

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv\Scripts\python -m pytest tests/test_adb.py -v` → all PASS.

- [ ] **Step 5: Commit**

```bash
git add tools/phone-cast/phonecast/adb.py tools/phone-cast/tests/test_adb.py
git commit -m "feat(phonecast): add adb wrapper and Android capability checks"
```

---

### Task 4: Server argument builder

**Files:**
- Create: `tools/phone-cast/phonecast/server_args.py`
- Test: `tools/phone-cast/tests/test_server_args.py`

**Interfaces:**
- Produces: `SERVER_VERSION = "5.2"`, `DEVICE_SERVER_PATH = "/data/local/tmp/phonecast-scrcpy-server-v5.2.jar"`, `display_args(screen: ScreenSettings, audio_codec: str = "opus") -> list[str]`, `camera_args(camera: CameraSettings) -> list[str]`, `args_have_audio(args: list[str]) -> bool`.

- [ ] **Step 1: Write failing tests** in `tests/test_server_args.py`

```python
import pytest
from phonecast.settings import ScreenSettings, CameraSettings
from phonecast.server_args import display_args, camera_args, args_have_audio

def test_display_defaults_exact():
    assert display_args(ScreenSettings()) == [
        "video=true", "audio=true", "control=false", "video_source=display",
        "audio_source=output", "video_codec=h264", "audio_codec=opus",
        "audio_bit_rate=192000", "max_size=1920", "max_fps=60",
        "video_bit_rate=16000000", "stay_awake=true", "cleanup=true",
        "send_device_meta=false",
    ]

def test_display_no_audio_and_native_size():
    args = display_args(ScreenSettings("asli", 30, 8, False))
    assert "audio=false" in args and "audio_source=output" not in args
    assert "audio_codec=opus" not in args and "audio_bit_rate=192000" not in args
    assert "max_size=0" not in args and not any(a.startswith("max_size=") for a in args)
    assert "max_fps=30" in args and "video_bit_rate=8000000" in args
    assert args_have_audio(args) is False

def test_display_aac_and_presets():
    args = display_args(ScreenSettings("1440p", 60, 20, True), audio_codec="aac")
    assert "audio_codec=aac" in args and "max_size=2560" in args and "video_bit_rate=20000000" in args
    assert display_args(ScreenSettings("720p", 30, 12, True))[8] == "max_size=1280"

def test_camera_defaults_exact():
    assert camera_args(CameraSettings()) == [
        "video=true", "audio=false", "control=false", "video_source=camera",
        "camera_facing=back", "video_codec=h264", "video_bit_rate=8000000",
        "camera_size=1920x1080", "camera_fps=30", "cleanup=true",
        "send_device_meta=false",
    ]

def test_camera_auto_and_front_never_have_camera_size():
    args = camera_args(CameraSettings("front", "auto", 60, 12, 90))
    assert "camera_facing=front" in args and "max_size=1920" in args
    assert "camera_fps=60" in args and "video_bit_rate=12000000" in args
    assert not any(a.startswith("camera_size=") for a in args)
    assert "rotation=90" not in " ".join(args)

def test_camera_explicit_sizes():
    for res, size in [("720p", "1280x720"), ("1440p", "2560x1440")]:
        args = camera_args(CameraSettings(resolution=res))
        assert f"camera_size={size}" in args
        assert not any(a.startswith("max_size=") for a in args)

def test_invalid_inputs_raise():
    with pytest.raises(ValueError):
        display_args(ScreenSettings(resolution="4320p"))
    with pytest.raises(ValueError):
        camera_args(CameraSettings(facing="side"))
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests/test_server_args.py -v` → FAIL `ModuleNotFoundError`.

- [ ] **Step 3: Implement `phonecast/server_args.py`**

Use `SCREEN_RESOLUTIONS` / `CAMERA_RESOLUTIONS` from settings. Raise `ValueError` for unknown resolution/facing or non-positive fps/bitrate. Emit lists in the exact order shown in the tests. `args_have_audio(args) = "audio=true" in args`.

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv\Scripts\python -m pytest tests/test_server_args.py -v` → all PASS.

- [ ] **Step 5: Commit**

```bash
git add tools/phone-cast/phonecast/server_args.py tools/phone-cast/tests/test_server_args.py
git commit -m "feat(phonecast): build scrcpy server arguments for screen and camera"
```

---

### Task 5: Video and audio decode pipelines

**Files:**
- Create: `tools/phone-cast/phonecast/video.py`
- Create: `tools/phone-cast/phonecast/audio.py`
- Test: `tools/phone-cast/tests/test_video.py`
- Test: `tools/phone-cast/tests/test_audio.py`

**Interfaces:**
- Produces: `VideoFrame(width, height, rgb: bytes)`; `VideoDecoder(on_frame, codec_factory=None)` with `reset(session: SessionInfo)`, `feed(packet: MediaPacket)`; `PcmRingBuffer(max_bytes=96000)` with `append(data)`, `read(max_bytes) -> bytes`, `clear()`, `available`; `AudioDecoder(on_pcm, codec_name="opus", codec_factory=None, resampler_factory=None)` with `set_config(data: bytes)`, `decode(packet: MediaPacket)`.
- `codec_factory(codec_name) -> codec` default: `av.CodecContext.create(codec_name, "r")`; `resampler_factory() -> av.AudioResampler` default `av.AudioResampler(format="s16", layout="stereo", rate=48000)`. Codec objects expose `.decode(av.Packet)`; tests use fakes returning frames exposing `to_ndarray(...)` (video: shape H×W×3 rgb24; audio: int16 numpy array).

- [ ] **Step 1: Write failing video tests** in `tests/test_video.py`

```python
import numpy as np
from phonecast.protocol import SessionInfo, MediaPacket
from phonecast.video import VideoDecoder, VideoFrame

class FakeAVFrame:
    def __init__(self, w, h, value):
        self._w, self._h, self._value = w, h, value
    def to_ndarray(self, format="rgb24"):
        return np.full((self._h, self._w, 3), self._value, dtype=np.uint8)

class FakeCodec:
    def __init__(self):
        self.packets = []
    def decode(self, packet):
        self.packets.append(packet)
        return [FakeAVFrame(2, 1, len(self.packets))]

def test_decode_emits_rgb_frame_and_merges_config():
    frames = []
    dec = VideoDecoder(frames.append, codec_factory=lambda name: FakeCodec())
    dec.reset(SessionInfo(2, 1))
    dec.feed(MediaPacket(0, False, True, b"cfg"))
    assert frames == []
    dec.feed(MediaPacket(1, True, False, b"idr"))
    assert frames == [VideoFrame(2, 1, bytes([1, 1, 1, 1, 1, 1]))]

def test_reset_drops_cached_config_and_continues():
    frames = []
    dec = VideoDecoder(frames.append, codec_factory=lambda name: FakeCodec())
    dec.reset(SessionInfo(2, 1))
    dec.feed(MediaPacket(0, False, True, b"cfg"))
    dec.reset(SessionInfo(1, 1))  # rotation / new session
    dec.feed(MediaPacket(1, True, False, b"idr2"))
    assert len(frames) == 1

def test_real_pyav_codec_creation_for_h264_and_rotation_reset():
    frames = []
    dec = VideoDecoder(frames.append)  # real PyAV H.264 decoder must construct without error
    dec.reset(SessionInfo(640, 480))
    dec.reset(SessionInfo(480, 640))
```

- [ ] **Step 2: Run video tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests/test_video.py -v` → FAIL `ModuleNotFoundError`.

- [ ] **Step 3: Implement `phonecast/video.py`**

- `VideoDecoder` holds `_on_frame`, `_codec_factory`, `_merger = H264PacketMerger()`, `_codec`, `_codec_name = "h264"`.
- `reset(session)`: create fresh codec via factory (`codec_factory(codec_name)`), fresh merger. `feed(packet)`: merged = merger.feed(packet); if None return; build `av.Packet(merged.data)`, set `packet.pts = merged.pts`, `packet.is_keyframe` (guard with hasattr/try for PyAV API differences — use `packet.pts =`, and set `packet.is_keyframe = True` when supported inside try/except AttributeError), then `for frame in codec.decode(packet):` convert with `frame.to_ndarray(format="rgb24")` → `np.ascontiguousarray(...).tobytes()`; dimension from frame (use `frame.width`/`frame.height` if present else array shape) and call `_on_frame(VideoFrame(w, h, rgb))`. Swallow `av.error.InvalidDataError`/`BlockingIOError` (caller needs more data): PyAV decode may raise `BlockingIOError` when no frame yet — catch and return.

- [ ] **Step 4: Run video tests to verify pass**

Run: `.venv\Scripts\python -m pytest tests/test_video.py -v` → all PASS.

- [ ] **Step 5: Write failing audio tests** in `tests/test_audio.py`

```python
from phonecast.protocol import MediaPacket
from phonecast.audio import PcmRingBuffer, AudioDecoder

def test_ring_buffer_fifo_and_read_limit():
    buf = PcmRingBuffer(max_bytes=16)
    buf.append(b"aaaa"); buf.append(b"bbbb")
    assert buf.available == 8
    assert buf.read(4) == b"aaaa"
    assert buf.read(100) == b"bbbb"
    assert buf.available == 0 and buf.read(4) == b""

def test_ring_buffer_overflow_drops_oldest_whole_frames():
    buf = PcmRingBuffer(max_bytes=12)  # 3 frames of 4 bytes (s16 stereo)
    buf.append(b"AAAA"); buf.append(b"BBBB")
    buf.append(b"CCCC"); buf.append(b"DDDD")  # 16 > 12 -> drop AAAA
    assert buf.available == 12
    assert buf.read(100) == b"BBBCCCCDDDD"

def test_ring_buffer_unaligned_append_drops_to_frame_boundary():
    buf = PcmRingBuffer(max_bytes=10)
    buf.append(b"123456")  # 6 ok
    buf.append(b"789012")  # 12 > 10 -> drop 4 bytes -> 8 bytes remain
    assert buf.available == 8 and buf.read(100) == b"34567890"

def test_ring_buffer_clear():
    buf = PcmRingBuffer(max_bytes=8); buf.append(b"abcd"); buf.clear()
    assert buf.available == 0

import numpy as np

class FakeAudioFrame:
    def __init__(self, data): self._data = data
    def to_ndarray(self): return self._data

class FakeResampler:
    def resample(self, frame):
        return [FakeAudioFrame(np.array([1, 2], dtype=np.int16))]

class FakeAudioCodec:
    def __init__(self): self.pts = []; self.extradata = b""
    def decode(self, packet):
        self.pts.append(packet)
        return [FakeAudioFrame(np.array([0, 0], dtype=np.int16))]

def test_audio_decoder_forwards_pcm_and_config():
    out = []
    dec = AudioDecoder(out.append, codec_factory=lambda name: FakeAudioCodec(),
                       resampler_factory=lambda: FakeResampler())
    dec.set_config(MediaPacket(0, False, True, b"OpusHead"))
    dec.decode(MediaPacket(48, False, False, b"pkt"))
    assert out == [b"\x01\x00\x02\x00"]
```

- [ ] **Step 6: Run audio tests to verify they fail, then implement `phonecast/audio.py`**

Run: `.venv\Scripts\python -m pytest tests/test_audio.py -v` → FAIL.
Implementation:
- `PcmRingBuffer`: `bytearray` storage; `FRAME_BYTES = 4` (s16 stereo). `append`: extend; if len > max_bytes, compute drop = len - max_bytes rounded **up** to a multiple of 4 so remainder length ≤ max_bytes and stays frame-aligned, delete from front. `read(max_bytes)`: take up to `max_bytes` (multiple of 4 if caller passes unaligned? simply min(len, max(0, max_bytes)) and return bytes, delete from front). `available` property returns len.
- `AudioDecoder(on_pcm, codec_factory=None, resampler_factory=None)`: `set_config(data)` stores extradata and creates codec via factory (`av.CodecContext.create(codec_name, "r")` default, `codec_name` passed to AudioDecoder constructor as first arg after on_pcm? NO — keep constructor `AudioDecoder(on_pcm, codec_name="opus", codec_factory=None, resampler_factory=None)`; callers pass `"opus"` or `"aac"`). Try setting `codec.extradata = data` (AttributeError ignored). `decode(packet)`: lazily create codec if missing; create `av.Packet(packet.data)`; `packet.pts = packet.pts`; decode frames (catch `BlockingIOError`); for each frame call `self._resampler.resample(frame)` (`resampler_factory` default `av.AudioResampler(format="s16", layout="stereo", rate=48000)`), convert each output frame with `to_ndarray().astype("<i2").tobytes()` and pass to `on_pcm`.

- [ ] **Step 7: Run audio tests to verify pass**

Run: `.venv\Scripts\python -m pytest tests/test_audio.py tests/test_video.py -v` → all PASS.

- [ ] **Step 8: Commit**

```bash
git add tools/phone-cast/phonecast/video.py tools/phone-cast/phonecast/audio.py tools/phone-cast/tests/test_video.py tools/phone-cast/tests/test_audio.py
git commit -m "feat(phonecast): add video/audio decoders and bounded PCM ring buffer"
```

---

### Task 6: Session orchestration (tunnel, server launch, reader loops)

**Files:**
- Create: `tools/phone-cast/phonecast/session.py`
- Test: `tools/phone-cast/tests/test_session.py`

**Interfaces:**
- Produces: `SessionCallbacks` dataclass (`on_session=None`, `on_frame=None`, `on_pcm=None`, `on_error=None`, `on_ended=None` — all optional callables), `SessionStreamError(RuntimeError)`, `read_video_loop(stream, on_frame, decoder_factory=None)`, `read_audio_loop(stream, on_pcm, decoder_factory=None)`, `class ScrcpySession(adb, serial, args, callbacks, *, server_jar: Path, accept_timeout: float = 15.0, listener_factory=None)` with `start()`, `stop()`, `is_running` property.

- [ ] **Step 1: Write failing loop tests** in `tests/test_session.py`

```python
import io, struct, threading, time, pytest
from phonecast.protocol import SessionInfo, MediaPacket
from phonecast.session import (
    SessionStreamError, SessionCallbacks, read_video_loop, read_audio_loop,
    ScrcpySession,
)

def header(pts=0, size=0, config=False, key=False):
    flags = pts | (1 << 62 if config else 0) | (1 << 61 if key else 0)
    return struct.pack(">QI", flags, size)

class FakeVideoDecoder:
    def __init__(self, on_frame): self.events = []
    def reset(self, info): self.events.append(("reset", info))
    def feed(self, pkt): self.events.append(("feed", pkt))

class FakeAudioDecoder:
    def __init__(self, on_pcm): self.events = []
    def set_config(self, data): self.events.append(("config", data))
    def decode(self, pkt): self.events.append(("decode", pkt.data))

def test_read_video_loop_resets_on_each_session():
    data = (b"h264" + struct.pack(">III", 0x80000000, 100, 200)
            + header(1, 2, key=True) + b"aa"
            + struct.pack(">III", 0x80000000, 200, 100)
            + header(2, 2) + b"bb")
    made = []
    def factory(on_frame):
        d = FakeVideoDecoder(on_frame); made.append(d); return d
    read_video_loop(io.BytesIO(data), lambda f: None, decoder_factory=factory)
    assert made[0].events == [
        ("reset", SessionInfo(100, 200)), ("feed", MediaPacket(1, True, False, b"aa")),
        ("reset", SessionInfo(200, 100)), ("feed", MediaPacket(2, False, False, b"bb"))]

def test_read_video_loop_rejects_disabled_and_wrong_codec():
    with pytest.raises(SessionStreamError):
        read_video_loop(io.BytesIO(b"\x00\x00\x00\x00"), lambda f: None)
    with pytest.raises(SessionStreamError):
        read_video_loop(io.BytesIO(b"h265"), lambda f: None)

def test_read_audio_loop_returns_quietly_when_disabled():
    got = []
    read_audio_loop(io.BytesIO(b"\x00\x00\x00\x00"), got.append)
    assert got == []

def test_read_audio_loop_config_error_raises():
    with pytest.raises(SessionStreamError):
        read_audio_loop(io.BytesIO(b"\x00\x00\x00\x01"), lambda b: None)

def test_read_audio_loop_decodes_config_and_packets():
    data = b"opus" + header(0, 4, config=True) + b"conf" + header(48, 2) + b"pk"
    made = []
    def factory(on_pcm):
        d = FakeAudioDecoder(on_pcm); made.append(d); return d
    read_audio_loop(io.BytesIO(data), lambda b: None, decoder_factory=factory)
    assert made[0].events == [("config", b"conf"), ("decode", b"pk")]

class FakeProc:
    def __init__(self): self._done = threading.Event(); self.stdout = io.StringIO("")
    def wait(self): self._done.wait(5.0); return 0
    def poll(self): return 0 if self._done.is_set() else None
    def terminate(self): self._done.set()
    def kill(self): self._done.set()
    def __enter__(self): return self
    def __exit__(self, *a): self.terminate()

class FakeListener:
    def __init__(self): self.closed = False
    def getsockname(self): return ("127.0.0.1", 5555)
    def settimeout(self, t): pass
    def accept(self): raise TimeoutError("timed out")
    def close(self): self.closed = True

class FakeAdb:
    def __init__(self): self.calls = []; self.proc = FakeProc()
    def ensure_server(self, serial, local_jar, device_path): self.calls.append(("ensure", serial, device_path))
    def reverse(self, serial, sock, port): self.calls.append(("reverse", serial, sock, port))
    def remove_reverse(self, serial, sock): self.calls.append(("remove_reverse", serial, sock))
    def start_server(self, serial, device_jar, version, args):
        self.calls.append(("start", serial, device_jar, version, list(args)))
        return self.proc

def test_session_reports_error_when_server_never_connects(tmp_path):
    adb = FakeAdb(); listener = FakeListener()
    errors, ended = [], threading.Event()
    cbs = SessionCallbacks(on_error=errors.append, on_ended=ended.set)
    s = ScrcpySession(adb, "SER", ["video=true", "audio=true"], cbs,
                      server_jar=tmp_path / "srv", accept_timeout=0.1,
                      listener_factory=lambda: listener)
    s.start()
    assert ended.wait(2.0), "session did not end on timeout"
    assert errors and errors[0]  # message must be non-empty
    assert listener.closed
    assert any(c[0] == "remove_reverse" for c in adb.calls)
    start = [c for c in adb.calls if c[0] == "start"][0]
    assert start[3] == "5.2"
    assert start[4][:2] == [f"scid={int(start[4][0][5:], 16):08x}", "log_level=warn"]
    assert start[4][2:] == ["video=true", "audio=true"]
    s.stop()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests/test_session.py -v` → FAIL `ModuleNotFoundError`.

- [ ] **Step 3: Implement `phonecast/session.py`**

- `read_video_loop`: `codec = read_codec_id(stream)`; wrap `StreamDisabledError` → `SessionStreamError`; require `codec == "h264"`; create `decoder = decoder_factory(on_frame)` (`VideoDecoder(on_frame)` default); iterate `iter_video_packets`: first item must be `SessionInfo` else `ProtocolError`; on `SessionInfo` → `decoder.reset(info)`; on `MediaPacket` → `decoder.feed(pkt)`. Propagate `ProtocolError` as `SessionStreamError`? Keep `ProtocolError` (subclass ValueError) caught by session runner; tests only expect SessionStreamError for codec issues.
- `read_audio_loop`: `codec = read_codec_id(stream)`; `StreamDisabledError` with `explicit=True` → return; `explicit=False` → raise `SessionStreamError`; accept `"opus"` or `"aac"`, else `SessionStreamError`; default `decoder_factory = lambda on_pcm: AudioDecoder(on_pcm, codec_name=codec)`; iterate `iter_audio_packets`: config → `decoder.set_config(pkt.data)`, else `decoder.decode(pkt)`.
- `ScrcpySession.start()` spawns daemon thread `_run`; `stop()` sets stop event, terminates proc, closes sockets/listener (idempotent).
- `_run`: `listener = listener_factory()` or default `socket.create_server(("127.0.0.1", 0))`; `listener.settimeout(accept_timeout)`; scid = `make_scid()`; port = `listener.getsockname()[1]`; `adb.ensure_server(serial, server_jar, DEVICE_SERVER_PATH)`; `adb.reverse(serial, socket_name(scid), port)`; launch with `adb.start_server(serial, DEVICE_SERVER_PATH, SERVER_VERSION, [f"scid={scid:08x}", "log_level=warn", *args])`; start daemon stdout-drain thread collecting lines in `collections.deque(maxlen=50)`; accept video socket then (if `args_have_audio(args)`) audio socket; on `TimeoutError`/`OSError` → cleanup and finish with error message `"Server tidak terhubung dalam {accept_timeout:.0f} detik. Pastikan HP terbuka, USB debugging diizinkan, dan kabel data terpasang."`; after accepts: `listener.close()`, `adb.remove_reverse(...)` best effort (wrap try/except). Start a monitor thread right after launch that waits `proc.wait()`; if the process exits before sockets are accepted, close the listener to unblock `accept()` and fail fast with the captured log lines. After accepts: start video reader thread (`read_video_loop(sock.makefile("rb"), cbs.on_frame)`), optional audio reader thread (audio errors must NOT call `on_error` for `explicit` disable; for other errors finish session with error message). `_finish(error)` guarded by lock + `_finished` flag: stops/closes sockets, terminates proc if alive, joins reader threads (skip self), calls `cbs.on_error(error)` if error, then `cbs.on_ended()`. On user `stop()`: no error, finish with `None`. Server exit code non-zero or unexpected EOF before stop → error includes last log lines.
- Message strings must be user-facing Indonesian, concise.

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv\Scripts\python -m pytest tests/test_session.py -v` → all PASS.

- [ ] **Step 5: Commit**

```bash
git add tools/phone-cast/phonecast/session.py tools/phone-cast/tests/test_session.py
git commit -m "feat(phonecast): orchestrate scrcpy sessions with tunnel, server launch, and reader loops"
```

---

### Task 7: Controller (lifecycle, restart-on-change, error isolation, AAC fallback, gating)

**Files:**
- Create: `tools/phone-cast/phonecast/controller.py`
- Test: `tools/phone-cast/tests/test_controller.py`

**Interfaces:**
- Produces: `SourceKind(StrEnum)` = `DISPLAY="display"`, `CAMERA="camera"`; `SourceState(StrEnum)` = `STOPPED`, `STARTING`, `RUNNING`, `ERROR`; `SessionHandle` Protocol (`start()`, `stop()`); `SessionFactory = Callable[[SourceKind, str, list[str], SessionCallbacks], SessionHandle]`; `PhoneCastController(adb, store, session_factory, server_jar, *, on_state=None, on_frame=None, on_pcm=None)`; methods `set_active_device(serial)`, `device_settings`, `capabilities`, `source_state(kind) -> SourceState`, `source_message(kind) -> str`, `start(kind)`, `stop(kind)`, `update_screen(screen)`, `update_camera(camera)`, `retry(kind)`, `shutdown()`.

- [ ] **Step 1: Write failing controller tests** in `tests/test_controller.py`

```python
from pathlib import Path
from phonecast.settings import CameraSettings, DeviceSettings, ScreenSettings, SettingsStore
from phonecast.controller import PhoneCastController, SourceKind, SourceState

class FakeAdb:
    def __init__(self, sdk=36): self.sdk = sdk
    def get_sdk(self, serial): return self.sdk

class FakeSession:
    def __init__(self, kind, serial, args, cbs):
        self.kind, self.serial, self.args, self.cbs = kind, serial, list(args), cbs
        self.start_count = self.stop_count = 0
    def start(self): self.start_count += 1
    def stop(self): self.stop_count += 1

class Harness:
    def __init__(self, tmp_path, sdk=36):
        self.sessions, self.states, self.frames, self.pcms = [], [], [], []
        self.adb = FakeAdb(sdk)
        self.store = SettingsStore(tmp_path / "settings.json")
        def factory(kind, serial, args, cbs):
            s = FakeSession(kind, serial, args, cbs); self.sessions.append(s); return s
        self.ctrl = PhoneCastController(
            self.adb, self.store, factory, Path("srv.jar"),
            on_state=lambda k, st, msg: self.states.append((k, st, msg)),
            on_frame=lambda k, f: self.frames.append((k, f)),
            on_pcm=self.pcms.append)
        self.ctrl.set_active_device("SER")
    def last(self, kind):
        return [s for s in self.sessions if s.kind == kind][-1]

def test_start_display_and_camera_build_args_and_state(tmp_path):
    h = Harness(tmp_path)
    h.ctrl.start(SourceKind.DISPLAY); h.ctrl.start(SourceKind.CAMERA)
    d, c = h.last(SourceKind.DISPLAY), h.last(SourceKind.CAMERA)
    assert d.serial == "SER"
    for a in ["video_source=display", "audio_source=output", "max_size=1920", "audio_codec=opus"]:
        assert a in d.args
    for a in ["video_source=camera", "camera_facing=back", "camera_size=1920x1080", "audio=false"]:
        assert a in c.args
    assert h.ctrl.source_state(SourceKind.DISPLAY) == SourceState.STARTING
    d.cbs.on_frame(object())
    assert h.ctrl.source_state(SourceKind.DISPLAY) == SourceState.RUNNING
    assert h.frames and h.frames[-1][0] == SourceKind.DISPLAY

def test_partial_failure_isolated_and_retry_only_failed(tmp_path):
    h = Harness(tmp_path)
    h.ctrl.start(SourceKind.DISPLAY); h.ctrl.start(SourceKind.CAMERA)
    d, c = h.last(SourceKind.DISPLAY), h.last(SourceKind.CAMERA)
    d.cbs.on_frame(object())
    c.cbs.on_error("camera_size tidak didukung"); c.cbs.on_ended()
    assert h.ctrl.source_state(SourceKind.CAMERA) == SourceState.ERROR
    assert "camera_size" in h.ctrl.source_message(SourceKind.CAMERA)
    assert h.ctrl.source_state(SourceKind.DISPLAY) == SourceState.RUNNING
    assert d.stop_count == 0
    h.ctrl.retry(SourceKind.CAMERA)
    assert len([s for s in h.sessions if s.kind == SourceKind.CAMERA]) == 2
    assert len([s for s in h.sessions if s.kind == SourceKind.DISPLAY]) == 1

def test_update_camera_restarts_only_camera_rotation_no_restart(tmp_path):
    h = Harness(tmp_path)
    h.ctrl.start(SourceKind.DISPLAY); h.ctrl.start(SourceKind.CAMERA)
    d, c = h.last(SourceKind.DISPLAY), h.last(SourceKind.CAMERA)
    h.ctrl.update_camera(CameraSettings(rotation=90))
    assert c.stop_count == 0 and len([s for s in h.sessions if s.kind == SourceKind.CAMERA]) == 1
    h.ctrl.update_camera(CameraSettings(facing="front", rotation=90))
    assert c.stop_count == 1 and d.stop_count == 0
    assert "camera_facing=front" in h.last(SourceKind.CAMERA).args
    assert h.store.get("SER").camera.facing == "front"

def test_audio_codec_fallback_opus_to_aac_once(tmp_path):
    h = Harness(tmp_path)
    h.ctrl.start(SourceKind.DISPLAY)
    s1 = h.last(SourceKind.DISPLAY)
    s1.cbs.on_error("Failed to initialize audio/opus, error 0xfffffffe"); s1.cbs.on_ended()
    s2 = h.last(SourceKind.DISPLAY)
    assert s2 is not s1 and "audio_codec=aac" in s2.args and "audio=true" in s2.args
    s2.cbs.on_error("Failed to initialize audio/opus, error 0xfffffffe"); s2.cbs.on_ended()
    assert len([s for s in h.sessions if s.kind == SourceKind.DISPLAY]) == 2
    assert h.ctrl.source_state(SourceKind.DISPLAY) == SourceState.ERROR

def test_capability_gating(tmp_path):
    h = Harness(tmp_path, sdk=29)
    h.ctrl.start(SourceKind.CAMERA)
    assert h.ctrl.source_state(SourceKind.CAMERA) == SourceState.ERROR
    assert "Android 12" in h.ctrl.source_message(SourceKind.CAMERA)
    assert not [s for s in h.sessions if s.kind == SourceKind.CAMERA]
    h.ctrl.start(SourceKind.DISPLAY)
    assert "audio=false" in h.last(SourceKind.DISPLAY).args

def test_stale_callbacks_after_restart_are_ignored(tmp_path):
    h = Harness(tmp_path)
    h.ctrl.start(SourceKind.DISPLAY)
    old = h.last(SourceKind.DISPLAY)
    old.cbs.on_frame(object())
    h.ctrl.update_screen(ScreenSettings("720p", 60, 16, True))
    old.cbs.on_ended()
    assert h.ctrl.source_state(SourceKind.DISPLAY) == SourceState.STARTING
    h.last(SourceKind.DISPLAY).cbs.on_frame(object())
    assert h.ctrl.source_state(SourceKind.DISPLAY) == SourceState.RUNNING

def test_set_active_device_loads_per_device_settings_and_shutdown(tmp_path):
    h = Harness(tmp_path)
    h.ctrl.start(SourceKind.DISPLAY)
    d = h.last(SourceKind.DISPLAY)
    h.store.save_device("B", DeviceSettings(screen=ScreenSettings("720p", 30, 8, False)))
    h.ctrl.set_active_device("B")
    assert d.stop_count == 1
    assert h.ctrl.device_settings().screen.resolution == "720p"
    h.ctrl.start(SourceKind.DISPLAY)
    assert "audio=false" in h.last(SourceKind.DISPLAY).args
    h.ctrl.shutdown()
    assert h.last(SourceKind.DISPLAY).stop_count == 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python -m pytest tests/test_controller.py -v` → FAIL `ModuleNotFoundError`.

- [ ] **Step 3: Implement `phonecast/controller.py`**

Rules:
- `set_active_device(serial)`: stop running sources, set serial, load `store.get(serial)`, reset `_audio_codec_override = {}`, fetch `adb.get_sdk(serial)` into `Capabilities` (exceptions → `sdk=0` capabilities none).
- `start(kind)`: no device → ERROR message; check capability (`display`: display; `camera`: camera) → ERROR message includes "Android 12" for camera / "Android 5" for display; build args (display uses `dataclasses.replace(screen, audio=screen.audio and caps.audio)`; camera uses camera settings); increment `_generation[kind]`; set STARTING, clear message; create callbacks closure capturing generation; factory returns handle → store & `handle.start()`.
- Callbacks: ignore if generation mismatch or handle not current. `on_frame(kind)`: first frame → state RUNNING (notify); forward `on_frame(kind, frame)`. `on_pcm`: forward `on_pcm(pcm)` (only display has audio); treat as running signal too. `on_error(msg)`: record in `_error[kind]`; state ERROR notify. `on_ended()`: if state != ERROR → STOPPED; notify; drop handle.
- AAC fallback: in `on_error`, if kind==DISPLAY, audio enabled, caps.audio, current override is "opus", and `"opus" in msg.lower()`: set override "aac", stop current handle, start new display session (generation increments). Only once because override becomes aac.
- `stop(kind)`: increment generation, stop handle, handle=None, state STOPPED, message "", notify.
- `update_screen(screen)`: persist to store for active serial; if display active (STARTING/RUNNING): stop internal without emitting STOPPED then start new. Same `update_camera(camera)`: if only rotation changed (old.facing/resolution/fps/bitrate_mbps equal) → persist only, no restart; otherwise restart if active. Camera errors persist only.
- `retry(kind)`: same as `start(kind)`.
- `shutdown()`: stop both, ignore notifications optional, no factory calls after.
- `server_jar` default path passed by caller.

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv\Scripts\python -m pytest tests/test_controller.py -v` → all PASS.

- [ ] **Step 5: Commit**

```bash
git add tools/phone-cast/phonecast/controller.py tools/phone-cast/tests/test_controller.py
git commit -m "feat(phonecast): add session controller with isolation, restart-on-change, and AAC fallback"
```

---

### Task 8: Qt UI, audio output, entry point, run script, README

**Files:**
- Create: `tools/phone-cast/phonecast/ui/__init__.py`
- Create: `tools/phone-cast/phonecast/ui/preview_window.py`
- Create: `tools/phone-cast/phonecast/ui/audio_output.py`
- Create: `tools/phone-cast/phonecast/ui/main_window.py`
- Create: `tools/phone-cast/phonecast/__main__.py`
- Create: `tools/phone-cast/run.bat`
- Create: `tools/phone-cast/README.md`
- Test: `tools/phone-cast/tests/test_ui_smoke.py`

**Interfaces:**
- Consumes: everything from Tasks 1–7.
- Produces: `PreviewWindow(rotation=0)` with `set_frame(VideoFrame)`, `set_rotation(deg)`, `closed = Signal()`; `AudioOutput` (`append(pcm: bytes)`, `stop()`); `MainWindow(controller, adb, store)`; `python -m phonecast` entry.

- [ ] **Step 1: Implement `ui/preview_window.py`**

`PreviewWindow(QWidget)`: window title set by caller (`"PhoneCast — Layar"` / `"PhoneCast — Kamera"`), black background, `setMinimumSize(320, 240)`, resize to frame aspect on first frame when width/height ratio differs; `set_frame(VideoFrame)` converts with `QImage(frame.rgb, frame.width, frame.height, 3 * frame.width, QImage.Format.Format_RGB888).copy()` then rotates via `QTransform().rotate(self._rotation)` if rotation non-zero; `paintEvent`: draw image scaled keeping aspect ratio centered, fill black; `closeEvent`: emit `closed`, accept. No toolbars/menus inside.

- [ ] **Step 2: Implement `ui/audio_output.py`**

`AudioOutput(QObject)` with `append(pcm: bytes)` thread-safe (called only on GUI thread via signal from MainWindow), `_ring = PcmRingBuffer(96000)`, `_start()` creates `QAudioFormat` s16/48000/2ch, `QAudioSink(QMediaDevices.defaultAudioOutput(), fmt)`, `setBufferSize(24000)`; push-mode `_io = sink.start()`; `QTimer(self, interval=20)` calls `_pump()`: if io and ring.available: write up to `min(ring.available, 19200)` bytes with `_io.write(...)`; `stop()` stops timer/sink & clears ring.

- [ ] **Step 3: Implement `ui/main_window.py`**

Layout (QMainWindow, central QWidget with QVBoxLayout):
- Device row: `QComboBox` (items `"{model} ({serial})"`, data serial), `QPushButton("Muat ulang")`, status label.
- `QGroupBox("Layar")` with checkable `QCheckBox("Aktifkan layar")`; combos `Resolusi` (`720p, 1080p, 1440p, Asli`), `FPS` (`30, 60`), `Bitrate` (`8, 12, 16, 20 Mbps`); `QCheckBox("Audio internal")`.
- `QGroupBox("Kamera")` checkable `QCheckBox("Aktifkan kamera")`; combos `Lensa` (`Belakang, Depan`), `Resolusi` (`Auto, 720p, 1080p, 1440p`), `FPS` (`30, 60`), `Rotasi` (`0°, 90°, 180°, 270°`), `Bitrate` (`4, 8, 12 Mbps`).
- Error/status label per source + `QPushButton("Mulai")`, `QPushButton("Berhenti")`, `QPushButton("Coba lagi")` (retry visible/enabled when any source ERROR).
- Behavior: device change → stop sources/close previews → `controller.set_active_device(serial)` → load settings into widgets → apply capability gating (`sdk < 31`: disable camera group + tooltip "Butuh Android 12+"; `sdk < 30`: uncheck & disable audio checkbox + tooltip "Butuh Android 11+"). Checkbox checked = source active: toggling on calls `controller.start(kind)`, off calls `controller.stop(kind)`. Changing a combo/spin while source active calls `controller.update_screen(...)` / `controller.update_camera(...)`; rotation change calls controller too (controller decides no restart). Preview windows created on `start`/first frame, titled as above; `preview.closed` → uncheck box + `controller.stop(kind)`; closing main window → `controller.shutdown()`. Frame/audio callbacks from controller arrive on worker threads: use `QObject` signal bridges (`frame_signal = Signal(object)`, `pcm_signal = Signal(bytes)`, `state_signal = Signal(object, object, str)`) connected with `Qt.ConnectionType.QueuedConnection` to GUI slots. Update preview via latest-frame overwrite (slot just sets latest QImage and calls `preview.set_frame`; fine at 60 fps; if needed coalesce with QTimer 16 ms — acceptable to call directly).
- Start button calls `controller.start` for checked sources; Stop calls `controller.stop` for running sources; Retry calls `controller.retry` for ERROR sources. On state change, update checkboxes/labels/enable state.

- [ ] **Step 4: Implement `phonecast/__main__.py` and `run.bat`**

`__main__.py`: `main()` creates `QApplication`, resolves `server_jar = Path(__file__).resolve().parent.parent / "vendor" / "scrcpy-server-v5.2"`; settings path `Path(os.environ.get("APPDATA", Path.home())) / "PhoneCast" / "settings.json"`; adb = `find_adb()`; if None show `QMessageBox.critical` with guidance and exit 1; `AdbClient(adb)`, `SettingsStore(path)`, default session factory `lambda kind, serial, args, cbs: ScrcpySession(adb_client, serial, args, cbs, server_jar=server_jar)`; controller with bridges; `MainWindow`; `app.exec()`.
`run.bat`:
```bat
@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv || exit /b 1
  .venv\Scripts\python -m pip install -r requirements-dev.txt || exit /b 1
)
.venv\Scripts\python -m phonecast
```

- [ ] **Step 5: Write smoke test** in `tests/test_ui_smoke.py`

Set `os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")` before importing PySide6. Test: `QApplication.instance() or QApplication([])`; build `PreviewWindow` and call `set_frame(VideoFrame(2, 1, b"\x00" * 6))`, `set_rotation(90)` without exception; build `AudioOutput`, `append(b"\x00" * 8)`, `stop()` without exception. Do not instantiate `MainWindow` in tests (needs adb/controller; verified in E2E).

- [ ] **Step 6: Run smoke test**

Run: `.venv\Scripts\python -m pytest tests/test_ui_smoke.py -v` → PASS.

- [ ] **Step 7: Write `README.md`**

Include: prerequisites (Windows 11, Python 3.14, Android SDK platform-tools/adb, kabel data, USB debugging + izin RSA di Xiaomi 14T Pro; HyperOS 3/Android 16 didukung), first run (`run.bat`), cara pakai, OBS setup (Window Capture pilih jendela `PhoneCast — Layar`/`PhoneCast — Kamera`, aktifkan **Client Area**; audio via **Application Audio Capture** target `python.exe` atau **Capture Audio** di Window Capture OBS 30.1+; fallback VB-Cable; matikan Desktop Audio agar tidak echo), catatan (speaker HP senyap saat audio internal, layar HP tetap menyala, konten FLAG_SECURE hitam, ganti lensa ±1–2 dtk, Android 11 wajib layar terbuka), troubleshooting (adb tidak terdeteksi/driver, unauthorized, Window Capture hitam → ganti Capture Method, Opus gagal → otomatis AAC), lisensi scrcpy Apache-2.0.

- [ ] **Step 8: Commit**

```bash
git add tools/phone-cast/phonecast/ui tools/phone-cast/phonecast/__main__.py tools/phone-cast/run.bat tools/phone-cast/README.md tools/phone-cast/tests/test_ui_smoke.py
git commit -m "feat(phonecast): add Qt UI, audio output, entry point, run script, and README"
```

---

### Task 9: End-to-end verification on Xiaomi 14T Pro + OBS, fixes, final commit

**Files:**
- Modify: any file under `tools/phone-cast/` needed for fixes; `tools/phone-cast/README.md` (add findings/known limitations if any).

- [ ] **Step 1: Run full unit suite**

Run: `.venv\Scripts\python -m pytest -v` (cwd `tools/phone-cast`) → all PASS.

- [ ] **Step 2: Prepare phone**

On Xiaomi 14T Pro: Settings → About phone → tap OS version to enable Developer options → Developer options → enable **USB debugging**; connect USB data cable directly to laptop; accept "Allow USB debugging" RSA prompt (check "Always allow"). Verify from repo: `& "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" devices -l` shows `device` and `adb -s <serial> shell getprop ro.build.version.sdk` returns ≥ 31 (expect 36). Keep phone unlocked.

- [ ] **Step 3: Launch app and verify display + audio in OBS**

Run `tools/phone-cast/run.bat`. Select device, check Layar (defaults 1080p60 16 Mbps audio on), click Mulai. Expected: window `PhoneCast — Layar` appears within ~2 s, preview updates, phone speaker becomes silent, PC audio plays. In OBS 33: add Window Capture `PhoneCast — Layar` with Client Area; add Application Audio Capture targeting `python.exe` (or enable Capture Audio on Window Capture). Verify audio+video in OBS, record 30 s test and check sync (target < ~100 ms). Measure PC CPU/RAM in Task Manager (target CPU ≤ ~20%, RAM ≤ ~300 MB). Click Berhenti; verify `adb reverse --list` empty and `adb shell ps -A | findstr scrcpy` shows nothing.

- [ ] **Step 4: Verify camera and lens switching**

Check Kamera (belakang, 1080p, 30 fps, 8 Mbps), click Mulai → window `PhoneCast — Kamera` shows camera feed; test Rotasi 0/90/180/270 updates live without restart; change Lensa ke Depan while running → camera restarts in 1–2 s, display session keeps running; run Layar + Kamera together; verify both previews and OBS captures work simultaneously. Check on-screen message on unsupported combo if encountered.

- [ ] **Step 5: Verify runtime behaviors**

- Change Layar resolution 1080p→720p while running → only Layar restarts, Kamera unaffected; store persisted (`%APPDATA%\PhoneCast\settings.json`).
- Close preview window via X → corresponding source stops, other keeps running.
- Stop both → states reset; restart works.
- Disconnect USB briefly → both sources go to ERROR with message; reconnect/authorize → Coba lagi works.

- [ ] **Step 6: Fix issues found (TDD where practical) and re-run suite**

For each bug: add a test if it is unit-testable (protocol/controller/args/settings); fix; run full suite; commit with descriptive message scoped to `tools/phone-cast/`. Update README with any device-specific finding (Xiaomi 14T Pro/HyperOS 3) and measured CPU/RAM.

- [ ] **Step 7: Final verification and commit**

Run full suite + `git status --short` (ensure no unintended files staged, only `tools/phone-cast/` changes intended). Commit remaining changes:
```bash
git add <changed files under tools/phone-cast/>
git commit -m "docs(phonecast): record Xiaomi 14T Pro + OBS verification results"
```
