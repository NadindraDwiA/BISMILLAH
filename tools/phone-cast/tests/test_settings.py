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
