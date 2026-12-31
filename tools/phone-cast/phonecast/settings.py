"""Persistent per-device settings for PhoneCast."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SCREEN_RESOLUTIONS: dict[str, int] = {
    "720p": 1280,
    "1080p": 1920,
    "1440p": 2560,
    "asli": 0,
}

CAMERA_RESOLUTIONS: dict[str, str | None] = {
    "auto": None,
    "720p": "1280x720",
    "1080p": "1920x1080",
    "1440p": "2560x1440",
    "2160p": "3840x2160",
}

SCREEN_FPS_OPTIONS = frozenset({30, 60})
SCREEN_BITRATE_OPTIONS = frozenset({8, 12, 16, 20, 24, 32, 48})
CAMERA_FACING_OPTIONS = frozenset({"back", "front"})
CAMERA_FPS_OPTIONS = frozenset({30, 60})
CAMERA_BITRATE_OPTIONS = frozenset({4, 8, 12, 16, 20, 24})
CAMERA_ROTATION_OPTIONS = frozenset({0, 90, 180, 270})

_SETTINGS_VERSION = 1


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
    rotation: int = 0           # manual rotation 0 | 90 | 180 | 270
    auto_rotation: bool = True  # follow camera sensor + display orientation


@dataclass
class DeviceSettings:
    screen: ScreenSettings = field(default_factory=ScreenSettings)
    camera: CameraSettings = field(default_factory=CameraSettings)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _int_choice(value: object, allowed: frozenset[int], default: int) -> int:
    if _is_int(value) and value in allowed:
        return value
    return default


def _validate_screen(raw: object) -> ScreenSettings:
    defaults = ScreenSettings()
    if not isinstance(raw, dict):
        return defaults

    resolution = raw.get("resolution")
    if not isinstance(resolution, str) or resolution not in SCREEN_RESOLUTIONS:
        resolution = defaults.resolution

    fps = _int_choice(raw.get("fps"), SCREEN_FPS_OPTIONS, defaults.fps)
    bitrate_mbps = _int_choice(
        raw.get("bitrate_mbps"), SCREEN_BITRATE_OPTIONS, defaults.bitrate_mbps
    )

    audio = raw.get("audio")
    if not isinstance(audio, bool):
        audio = defaults.audio

    return ScreenSettings(
        resolution=resolution,
        fps=fps,
        bitrate_mbps=bitrate_mbps,
        audio=audio,
    )


def _validate_camera(raw: object) -> CameraSettings:
    defaults = CameraSettings()
    if not isinstance(raw, dict):
        return defaults

    facing = raw.get("facing")
    if not isinstance(facing, str) or facing not in CAMERA_FACING_OPTIONS:
        facing = defaults.facing

    resolution = raw.get("resolution")
    if not isinstance(resolution, str) or resolution not in CAMERA_RESOLUTIONS:
        resolution = defaults.resolution

    fps = _int_choice(raw.get("fps"), CAMERA_FPS_OPTIONS, defaults.fps)
    bitrate_mbps = _int_choice(
        raw.get("bitrate_mbps"), CAMERA_BITRATE_OPTIONS, defaults.bitrate_mbps
    )
    rotation = _int_choice(raw.get("rotation"), CAMERA_ROTATION_OPTIONS, defaults.rotation)
    auto_rotation = raw.get("auto_rotation")
    if not isinstance(auto_rotation, bool):
        auto_rotation = defaults.auto_rotation

    return CameraSettings(
        facing=facing,
        resolution=resolution,
        fps=fps,
        bitrate_mbps=bitrate_mbps,
        rotation=rotation,
        auto_rotation=auto_rotation,
    )


def _validate_device(raw: object) -> DeviceSettings:
    if not isinstance(raw, dict):
        return DeviceSettings()
    return DeviceSettings(
        screen=_validate_screen(raw.get("screen")),
        camera=_validate_camera(raw.get("camera")),
    )


class SettingsStore:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def _load_raw(self) -> dict[str, Any]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if not isinstance(data, dict):
            data = {}
        devices = data.get("devices")
        if not isinstance(devices, dict):
            devices = {}
        data["version"] = _SETTINGS_VERSION
        data["devices"] = devices
        return data

    def get(self, serial: str) -> DeviceSettings:
        data = self._load_raw()
        return _validate_device(data["devices"].get(serial))

    def get_preview_size(self) -> str:
        data = self._load_raw()
        value = data.get("preview_size")
        if not isinstance(value, str) or value not in ("kecil", "sedang", "besar", "native"):
            return "sedang"
        return value

    def set_preview_size(self, mode: str) -> None:
        if mode not in ("kecil", "sedang", "besar", "native"):
            mode = "sedang"
        data = self._load_raw()
        data["preview_size"] = mode
        self._write_raw(data)

    def get_adb_path(self) -> str:
        data = self._load_raw()
        value = data.get("adb_path")
        if not isinstance(value, str):
            return ""
        return value.strip()

    def set_adb_path(self, path: str) -> None:
        data = self._load_raw()
        value = path.strip() if isinstance(path, str) else ""
        if value:
            data["adb_path"] = value
        else:
            data.pop("adb_path", None)
        self._write_raw(data)

    def save_device(self, serial: str, settings: DeviceSettings) -> None:
        data = self._load_raw()
        data["devices"][serial] = asdict(settings)
        self._write_raw(data)

    def _write_raw(self, data: dict[str, Any]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_name(self._path.name + ".tmp")
        try:
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            tmp.replace(self._path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
