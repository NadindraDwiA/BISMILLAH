import json
from pathlib import Path
import pytest
from phonecast.settings import (
    CameraSettings, DeviceSettings, ScreenSettings, SettingsStore,
    SCREEN_RESOLUTIONS, CAMERA_RESOLUTIONS,
)

def test_defaults():
    ds = DeviceSettings()
    assert ds.screen == ScreenSettings("1080p", 60, 16, True)
    assert ds.camera == CameraSettings("back", "1080p", 30, 8, 0)
    assert SCREEN_RESOLUTIONS == {"720p": 1280, "1080p": 1920, "1440p": 2560, "asli": 0}
    assert CAMERA_RESOLUTIONS == {"auto": None, "720p": "1280x720", "1080p": "1920x1080", "1440p": "2560x1440", "2160p": "3840x2160"}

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


def test_adb_path_roundtrip_and_tolerant_reads(tmp_path: Path):
    p = tmp_path / "settings.json"
    store = SettingsStore(p)
    assert store.get_adb_path() == ""
    store.set_adb_path("  C:/tools/platform-tools/adb.exe  ")
    assert SettingsStore(p).get_adb_path() == "C:/tools/platform-tools/adb.exe"
    # Device settings and adb_path coexist.
    store.save_device("SER", DeviceSettings())
    assert store.get_adb_path() == "C:/tools/platform-tools/adb.exe"
    store.set_adb_path("")
    assert store.get_adb_path() == ""
    # Invalid stored values are ignored.
    p.write_text(json.dumps({"adb_path": 123}), encoding="utf-8")
    assert store.get_adb_path() == ""
    p.write_text("{bad", encoding="utf-8")
    assert store.get_adb_path() == ""


def test_camera_auto_rotation_defaults_persists_and_validates(tmp_path: Path):
    assert CameraSettings().auto_rotation is True

    # Old settings files without auto_rotation get the new automatic default.
    p = tmp_path / "old.json"
    p.write_text(json.dumps({"version": 1, "devices": {"X": {"camera": {"rotation": 180}}}}), encoding="utf-8")
    cam = SettingsStore(p).get("X").camera
    assert cam.auto_rotation is True and cam.rotation == 180

    store = SettingsStore(tmp_path / "new.json")
    custom = DeviceSettings(camera=CameraSettings("front", "720p", 30, 8, 270, False))
    store.save_device("Y", custom)
    loaded = SettingsStore(tmp_path / "new.json").get("Y").camera
    assert loaded.auto_rotation is False and loaded.rotation == 270

    p.write_text(json.dumps({"version": 1, "devices": {"X": {"camera": {"auto_rotation": "yes"}}}}), encoding="utf-8")
    assert SettingsStore(p).get("X").camera.auto_rotation is True


def test_preview_size_setting_and_higher_quality_options(tmp_path: Path):
    store = SettingsStore(tmp_path / "s.json")
    assert store.get_preview_size() == "sedang"
    store.set_preview_size("kecil")
    assert SettingsStore(tmp_path / "s.json").get_preview_size() == "kecil"
    store.set_preview_size("ngawur")
    assert store.get_preview_size() == "sedang"

    assert "2160p" in CAMERA_RESOLUTIONS
    assert CAMERA_RESOLUTIONS["2160p"] == "3840x2160"
    custom = DeviceSettings(
        screen=ScreenSettings("1440p", 60, 32, True),
        camera=CameraSettings("back", "2160p", 30, 24, 0, True),
    )
    store.save_device("SER", custom)
    assert SettingsStore(tmp_path / "s.json").get("SER") == custom


def test_failed_write_cleans_up_tmp_file(tmp_path: Path, monkeypatch):
    target = tmp_path / "settings.json"
    store = SettingsStore(target)
    def fail_replace(self, other):
        raise OSError("disk full")
    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError):
        store.save_device("X", DeviceSettings())
    assert not target.with_name(target.name + ".tmp").exists()
