import subprocess
from pathlib import Path
import pytest
from phonecast.adb import (
    AdbClient, AdbError, Device, Capabilities, find_adb, supports_display,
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
    assert run.calls[0][1:] == ["devices", "-l"]

def test_get_sdk():
    run = fake_runner(["36\n"])
    adb = AdbClient(Path("C:/fake/adb.exe"), runner=run)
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


def test_start_server_argv():
    calls = []
    def fake_popen(argv, **kwargs):
        calls.append((argv, kwargs))
        return object()
    adb = AdbClient(Path("C:/fake/adb.exe"), popen=fake_popen)
    adb.start_server("SER", "/data/local/tmp/s.jar", "5.2", ["video=true", "audio=false"])
    argv, kwargs = calls[0]
    assert argv == [
        "C:\\fake\\adb.exe", "-s", "SER", "shell",
        "CLASSPATH=/data/local/tmp/s.jar", "app_process", "/",
        "com.genymobile.scrcpy.Server", "5.2", "video=true", "audio=false",
    ]
    assert kwargs["stdout"] == subprocess.PIPE
    assert kwargs["stderr"] == subprocess.STDOUT


def test_run_raises_adb_error_with_stderr():
    def failing(args, timeout=15.0):
        return subprocess.CompletedProcess(args, 1, stdout="", stderr="device offline\n")
    adb = AdbClient(Path("C:/fake/adb.exe"), runner=failing)
    with pytest.raises(AdbError, match="device offline"):
        adb.list_devices()


def test_display_rotation_deg_parses_input_and_falls_back_to_window():
    run = fake_runner(["Viewport INTERNAL: displayId=0, orientation=1, logicalFrame=[0, 0, 2712, 1220]\n"])
    adb = AdbClient(Path("C:/fake/adb.exe"), runner=run)
    assert adb.display_rotation_deg("SER") == 90
    assert "dumpsys input" in " ".join(run.calls[0])

    run = fake_runner(["", "mCurrentRotation=ROTATION_270\n"])
    adb = AdbClient(Path("C:/fake/adb.exe"), runner=run)
    assert adb.display_rotation_deg("SER") == 270

    run = fake_runner(["", ""])
    adb = AdbClient(Path("C:/fake/adb.exe"), runner=run)
    assert adb.display_rotation_deg("SER") is None


def test_camera_sensor_orientation_parses_facing_pairs():
    out = "Facing: Back\nOrientation: 90\nFacing: Front\nOrientation: 270\nFacing: Back\nOrientation: 90\n"
    run = fake_runner([out, out, ""])
    adb = AdbClient(Path("C:/fake/adb.exe"), runner=run)
    assert adb.camera_sensor_orientation("SER", "back") == 90
    assert adb.camera_sensor_orientation("SER", "front") == 270
    assert adb.camera_sensor_orientation("SER", "external") is None
    assert "dumpsys media.camera" in " ".join(run.calls[0])


def test_physical_rotation_deg_maps_accelerometer_to_clockwise_tilt():
    sensor_list = (
        "0x00000001) lsm6dsvq_acc | st | ver: 1 | "
        "type: android.sensor.accelerometer(1) | perm: n/a | flags: 0x00000000\n"
    )
    def recent(x, y, z):
        return (
            "\t10 (ts=1.0, wall=10:53:34) "
            f"{x}, {y}, {z}, \n"
        )
    cases = [
        ((0.0, 9.8, 0.0), 0),
        ((-9.8, 0.0, 0.0), 90),
        ((0.0, -9.8, 0.0), 180),
        ((9.8, 0.0, 0.0), 270),
        ((0.0, 0.0, 9.8), None),  # flat: ambiguous, hold previous
    ]
    for (x, y, z), expected in cases:
        run = fake_runner([sensor_list, recent(x, y, z)])
        adb = AdbClient(Path("C:/fake/adb.exe"), runner=run)
        assert adb.physical_rotation_deg("SER") == expected
        assert "dumpsys sensorservice" in " ".join(run.calls[0])

    # Sensor name is cached; a second poll only needs the events query.
    run = fake_runner([sensor_list, recent(0.0, 9.8, 0.0), recent(-9.8, 0.0, 0.0)])
    adb = AdbClient(Path("C:/fake/adb.exe"), runner=run)
    assert adb.physical_rotation_deg("SER") == 0
    assert adb.physical_rotation_deg("SER") == 90
    assert len(run.calls) == 3

    # Missing sensor information falls back cleanly.
    run = fake_runner(["", ""])
    adb = AdbClient(Path("C:/fake/adb.exe"), runner=run)
    assert adb.physical_rotation_deg("SER") is None


def test_find_adb_configured_env_and_fallback(tmp_path: Path, monkeypatch):
    for name in ("ADB", "ANDROID_HOME", "ANDROID_SDK_ROOT", "LOCALAPPDATA", "PATH"):
        monkeypatch.delenv(name, raising=False)
    adb = tmp_path / "platform-tools" / "adb.exe"
    adb.parent.mkdir(parents=True)
    adb.write_bytes(b"")

    # Configured path wins.
    assert find_adb(adb) == adb
    # Configured missing path falls through to ADB env var.
    monkeypatch.setenv("ADB", str(adb))
    assert find_adb(tmp_path / "missing.exe") == adb
    monkeypatch.delenv("ADB")
    # ANDROID_HOME fallback.
    monkeypatch.setenv("ANDROID_HOME", str(tmp_path))
    assert find_adb() == adb
    monkeypatch.delenv("ANDROID_HOME")
    assert find_adb() is None
