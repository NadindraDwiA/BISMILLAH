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
