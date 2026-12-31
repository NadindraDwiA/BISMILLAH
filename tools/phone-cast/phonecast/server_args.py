"""Build scrcpy-server v5.2 key=value arguments for screen and camera modes."""

from __future__ import annotations

from phonecast.settings import (
    CAMERA_FACING_OPTIONS,
    CAMERA_RESOLUTIONS,
    SCREEN_RESOLUTIONS,
    CameraSettings,
    ScreenSettings,
)

SERVER_VERSION = "5.2"
DEVICE_SERVER_PATH = "/data/local/tmp/phonecast-scrcpy-server-v5.2.jar"


def _validate_positive_int(value: object, name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def display_args(screen: ScreenSettings, audio_codec: str = "opus") -> list[str]:
    if screen.resolution not in SCREEN_RESOLUTIONS:
        raise ValueError(f"unknown screen resolution: {screen.resolution!r}")
    fps = _validate_positive_int(screen.fps, "fps")
    bitrate_mbps = _validate_positive_int(screen.bitrate_mbps, "bitrate_mbps")
    if not isinstance(audio_codec, str) or not audio_codec:
        raise ValueError("audio_codec must be a non-empty string")

    args = [
        "video=true",
        f"audio={'true' if screen.audio else 'false'}",
        "control=false",
        "video_source=display",
    ]
    if screen.audio:
        args.append("audio_source=output")
    args.append("video_codec=h264")
    if screen.audio:
        args.append(f"audio_codec={audio_codec}")
        args.append("audio_bit_rate=192000")
    max_size = SCREEN_RESOLUTIONS[screen.resolution]
    if max_size:
        args.append(f"max_size={max_size}")
    args.extend(
        [
            f"max_fps={fps}",
            f"video_bit_rate={bitrate_mbps * 1_000_000}",
            "stay_awake=true",
            "cleanup=true",
            "send_device_meta=false",
        ]
    )
    return args


def camera_args(camera: CameraSettings) -> list[str]:
    if camera.facing not in CAMERA_FACING_OPTIONS:
        raise ValueError(f"unknown camera facing: {camera.facing!r}")
    if camera.resolution not in CAMERA_RESOLUTIONS:
        raise ValueError(f"unknown camera resolution: {camera.resolution!r}")
    fps = _validate_positive_int(camera.fps, "fps")
    bitrate_mbps = _validate_positive_int(camera.bitrate_mbps, "bitrate_mbps")

    args = [
        "video=true",
        "audio=false",
        "control=false",
        "video_source=camera",
        f"camera_facing={camera.facing}",
        "video_codec=h264",
        f"video_bit_rate={bitrate_mbps * 1_000_000}",
    ]
    size = CAMERA_RESOLUTIONS[camera.resolution]
    if size is None:
        args.append("max_size=1920")
    else:
        args.append(f"camera_size={size}")
    args.extend(
        [
            f"camera_fps={fps}",
            "cleanup=true",
            "send_device_meta=false",
        ]
    )
    return args


def args_have_audio(args: list[str]) -> bool:
    return "audio=true" in args
