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
    for res, size in [("720p", "1280x720"), ("1440p", "2560x1440"), ("2160p", "3840x2160")]:
        args = camera_args(CameraSettings(resolution=res))
        assert f"camera_size={size}" in args
        assert not any(a.startswith("max_size=") for a in args)

def test_invalid_inputs_raise():
    with pytest.raises(ValueError):
        display_args(ScreenSettings(resolution="4320p"))
    with pytest.raises(ValueError):
        camera_args(CameraSettings(facing="side"))
    with pytest.raises(ValueError):
        display_args(ScreenSettings(fps=0))
    with pytest.raises(ValueError):
        display_args(ScreenSettings(bitrate_mbps=-1))
    with pytest.raises(ValueError):
        display_args(ScreenSettings(), audio_codec="")
    with pytest.raises(ValueError):
        camera_args(CameraSettings(resolution="720p", fps=0))
    with pytest.raises(ValueError):
        camera_args(CameraSettings(resolution="720p", bitrate_mbps=0))
