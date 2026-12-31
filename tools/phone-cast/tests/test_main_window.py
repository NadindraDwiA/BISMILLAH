"""Offscreen tests for MainWindow with a fake adb and fake sessions."""

import os
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QApplication

from phonecast.adb import Device
from phonecast.controller import PhoneCastController, SourceKind, SourceState
from phonecast.settings import DeviceSettings, ScreenSettings, SettingsStore
from phonecast.ui.main_window import ControllerBridge, MainWindow
from phonecast.video import VideoFrame

_APP: QApplication | None = None


def _get_app() -> QApplication:
    global _APP
    _APP = QApplication.instance() or QApplication([])
    return _APP


def _pump_until(predicate, timeout: float = 3.0) -> bool:
    app = _get_app()
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    app.processEvents()
    return bool(predicate())


class FakeAdb:
    def __init__(self, devices=None, sdks=None):
        self.devices = list(devices or [])
        self.sdks = dict(sdks or {})
        self.list_calls = []
        self.sdk_calls = []
        self.list_gate: threading.Event | None = None

    def list_devices(self):
        self.list_calls.append(threading.current_thread())
        gate = self.list_gate
        if gate is not None:
            gate.wait(5.0)
        return list(self.devices)

    def get_sdk(self, serial):
        self.sdk_calls.append((serial, threading.current_thread()))
        if serial not in self.sdks:
            raise RuntimeError(f"unknown serial: {serial}")
        return self.sdks[serial]


class FakeSession:
    def __init__(self, kind, serial, args, cbs):
        self.kind = kind
        self.serial = serial
        self.args = list(args)
        self.cbs = cbs
        self.start_count = 0
        self.stop_count = 0

    def start(self):
        self.start_count += 1

    def stop(self):
        self.stop_count += 1


class WindowHarness:
    def __init__(self, tmp_path, adb, store=None):
        self.adb = adb
        self.sessions = []
        self.store = store or SettingsStore(tmp_path / "settings.json")
        self.bridge = ControllerBridge()

        def factory(kind, serial, args, cbs):
            session = FakeSession(kind, serial, args, cbs)
            self.sessions.append(session)
            return session

        self.ctrl = PhoneCastController(
            adb,
            self.store,
            factory,
            Path("srv.jar"),
            on_state=self.bridge.on_state,
            on_frame=self.bridge.on_frame,
            on_pcm=self.bridge.on_pcm,
        )
        self.window = MainWindow(self.ctrl, adb, self.store, self.bridge)

    def sessions_for(self, kind):
        return [s for s in self.sessions if s.kind == kind]

    def wait_ready(self, serial, timeout=3.0):
        return _pump_until(
            lambda: (
                self.window._active_serial == serial
                and not self.window._activating
                and not self.window._devices_loading
                and self.window.device_combo.count() > 0
            ),
            timeout,
        )

    def close(self):
        self.window.close()
        _get_app().processEvents()


def test_refresh_and_activation_run_off_gui_thread(tmp_path):
    _get_app()
    adb = FakeAdb(
        [Device("A", "device", "Phone A")], {"A": 36}
    )
    gate = threading.Event()
    adb.list_gate = gate
    h = WindowHarness(tmp_path, adb)
    try:
        assert h.window.device_status.text() == "Memuat perangkat..."
        assert not h.window.refresh_button.isEnabled()
        assert _pump_until(lambda: bool(adb.list_calls))
        assert adb.list_calls[0] is not threading.main_thread()
        gate.set()
        assert h.wait_ready("A")
        assert h.window.device_combo.itemText(0) == "Phone A (A)"
        assert h.window.device_status.text() == "Terhubung"
        assert h.window.refresh_button.isEnabled()
        assert adb.sdk_calls
        assert adb.sdk_calls[0][1] is not threading.main_thread()
        assert adb.sdk_calls[0][0] == "A"
    finally:
        gate.set()
        h.close()


def test_close_while_devices_loading_is_safe(tmp_path):
    _get_app()
    adb = FakeAdb([Device("A", "device", "Phone A")], {"A": 36})
    gate = threading.Event()
    adb.list_gate = gate
    h = WindowHarness(tmp_path, adb)
    try:
        assert _pump_until(lambda: bool(adb.list_calls))
        h.window.close()
        gate.set()
        _pump_until(lambda: False, timeout=0.05)
        assert len(adb.list_calls) == 1
    finally:
        gate.set()
        h.close()


def test_checkbox_semantics_restart_rotation_and_preview_close(tmp_path):
    _get_app()
    adb = FakeAdb([Device("A", "device", "Phone A")], {"A": 36})
    h = WindowHarness(tmp_path, adb)
    try:
        assert h.wait_ready("A")

        h.window.screen_check.setChecked(True)
        assert _pump_until(
            lambda: len(h.sessions_for(SourceKind.DISPLAY)) == 1
            and SourceKind.DISPLAY in h.window._previews
        )
        display_session = h.sessions_for(SourceKind.DISPLAY)[0]
        assert display_session.serial == "A"
        assert "video_source=display" in display_session.args

        display_session.cbs.on_frame(VideoFrame(2, 1, b"\x00" * 6))
        assert _pump_until(
            lambda: h.window._states[SourceKind.DISPLAY] == SourceState.RUNNING
            and h.window._previews[SourceKind.DISPLAY]._image is not None
        )

        h.window.screen_check.setChecked(False)
        _get_app().processEvents()
        assert display_session.stop_count == 1
        assert SourceKind.DISPLAY not in h.window._previews
        assert h.window._states[SourceKind.DISPLAY] == SourceState.STOPPED
        assert not h.window.screen_check.isChecked()

        h.window.camera_check.setChecked(True)
        assert _pump_until(
            lambda: len(h.sessions_for(SourceKind.CAMERA)) == 1
            and SourceKind.CAMERA in h.window._previews
        )
        camera_session = h.sessions_for(SourceKind.CAMERA)[0]
        preview = h.window._previews[SourceKind.CAMERA]

        rotation_index = h.window.camera_rotation_combo.findData(90)
        h.window.camera_rotation_combo.setCurrentIndex(rotation_index)
        _get_app().processEvents()
        assert camera_session.stop_count == 0
        assert len(h.sessions_for(SourceKind.CAMERA)) == 1
        assert preview._rotation == 90

        facing_index = h.window.camera_facing_combo.findData("front")
        h.window.camera_facing_combo.setCurrentIndex(facing_index)
        assert _pump_until(lambda: len(h.sessions_for(SourceKind.CAMERA)) == 2)
        assert camera_session.stop_count == 1
        new_session = h.sessions_for(SourceKind.CAMERA)[1]
        assert "camera_facing=front" in new_session.args
        assert _pump_until(
            lambda: SourceKind.CAMERA in h.window._previews
        )
        preview = h.window._previews[SourceKind.CAMERA]

        preview.close()
        assert _pump_until(lambda: not h.window.camera_check.isChecked())
        assert SourceKind.CAMERA not in h.window._previews
        assert new_session.stop_count == 1
        assert h.window._states[SourceKind.CAMERA] == SourceState.STOPPED
    finally:
        h.close()


def test_device_switch_gating_and_settings_reload(tmp_path):
    _get_app()
    adb = FakeAdb(
        [Device("A", "device", "Phone A"), Device("B", "device", "Phone B")],
        {"A": 36, "B": 29},
    )
    h = WindowHarness(tmp_path, adb)
    try:
        assert h.wait_ready("A")
        assert h.window.camera_group.isEnabled()
        assert h.window.audio_check.isEnabled()
        assert h.window.screen_resolution_combo.currentData() == "1080p"

        h.window.screen_check.setChecked(True)
        assert _pump_until(
            lambda: len(h.sessions_for(SourceKind.DISPLAY)) == 1
            and SourceKind.DISPLAY in h.window._previews
        )
        old_session = h.sessions_for(SourceKind.DISPLAY)[0]

        h.store.save_device(
            "B",
            DeviceSettings(
                screen=ScreenSettings("720p", 30, 8, True)
            ),
        )

        h.window.device_combo.setCurrentIndex(1)
        assert _pump_until(
            lambda: (
                h.window._active_serial == "B"
                and not h.window._activating
                and h.ctrl.capabilities().sdk == 29
            )
        )
        assert old_session.stop_count == 1
        assert not h.window._previews
        assert not h.window.screen_check.isChecked()
        assert h.window.screen_resolution_combo.currentData() == "720p"
        assert not h.window.camera_group.isEnabled()
        assert not h.window.audio_check.isEnabled()
        assert not h.window.audio_check.isChecked()

        h.window.screen_check.setChecked(True)
        assert _pump_until(
            lambda: len(h.sessions_for(SourceKind.DISPLAY)) == 2
        )
        new_session = h.sessions_for(SourceKind.DISPLAY)[1]
        assert new_session.serial == "B"
        assert "audio=false" in new_session.args
        assert "max_size=1280" in new_session.args
    finally:
        h.close()


def test_camera_rotation_formula_back_and_front():
    from phonecast.ui.main_window import MainWindow

    calc = MainWindow._camera_rotation_from_sensor
    # Back camera sensor 90, front sensor 270 (both need 90 when upright).
    assert calc(90, "back", 0, 0) == 90
    assert calc(270, "front", 0, 0) == 90
    assert calc(90, "back", 270, 0) == 0
    assert calc(90, "back", 90, 0) == 180
    assert calc(270, "front", 270, 0) == 0
    # Fallback to display rotation when accelerometer is unavailable.
    assert calc(90, "back", None, 90) == 0
    assert calc(270, "front", None, 90) == 0


def test_preview_size_mode_defaults_persists_and_updates_preview(tmp_path):
    _get_app()
    adb = FakeAdb([Device("A", "device", "Phone A")], {"A": 36})
    h = WindowHarness(tmp_path, adb)
    try:
        assert h.wait_ready("A")
        assert h.window.preview_size_combo.currentData() == "sedang"
        assert h.store.get_preview_size() == "sedang"

        h.window.screen_check.setChecked(True)
        assert _pump_until(
            lambda: len(h.sessions_for(SourceKind.DISPLAY)) == 1
            and SourceKind.DISPLAY in h.window._previews
        )
        session = h.sessions_for(SourceKind.DISPLAY)[0]
        session.cbs.on_frame(VideoFrame(640, 360, bytes(640 * 360 * 3)))
        preview = h.window._previews[SourceKind.DISPLAY]
        assert _pump_until(lambda: preview._image is not None, 2.0)
        assert preview.maximumWidth() > 640  # resizable fit mode

        native_index = h.window.preview_size_combo.findData("native")
        h.window.preview_size_combo.setCurrentIndex(native_index)
        assert h.store.get_preview_size() == "native"
        assert preview.minimumSize() == preview.maximumSize()

        small_index = h.window.preview_size_combo.findData("kecil")
        h.window.preview_size_combo.setCurrentIndex(small_index)
        assert h.store.get_preview_size() == "kecil"
        assert preview.maximumWidth() > 640
    finally:
        h.close()


def test_camera_auto_rotation_follows_device_orientation(tmp_path, monkeypatch):
    _get_app()
    import phonecast.ui.main_window as mw

    monkeypatch.setattr(mw, "_ROTATION_POLL_INTERVAL_S", 0.03)

    class RotatingAdb(FakeAdb):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.display_rotation = 0
            self.physical_rotation = 0
            self.sensor = {"back": 90, "front": 270}

        def display_rotation_deg(self, serial):
            return self.display_rotation

        def physical_rotation_deg(self, serial):
            return self.physical_rotation

        def camera_sensor_orientation(self, serial, facing):
            return self.sensor.get(facing)

    adb = RotatingAdb([Device("A", "device", "Phone A")], {"A": 36})
    h = WindowHarness(tmp_path, adb)
    try:
        assert h.wait_ready("A")
        h.window.camera_check.setChecked(True)
        assert _pump_until(
            lambda: len(h.sessions_for(SourceKind.CAMERA)) == 1
            and SourceKind.CAMERA in h.window._previews
        )
        preview = h.window._previews[SourceKind.CAMERA]
        # Portrait upright back camera (sensor 90, tilt 0) -> rotate 90.
        assert _pump_until(lambda: preview._rotation == 90, 2.0)

        # Physical rotation follows the accelerometer even with display
        # auto-rotate off: top edge left (270) -> raw landscape is upright (0).
        adb.physical_rotation = 270
        assert _pump_until(lambda: preview._rotation == 0, 2.0)

        # Top edge right (90 clockwise) -> rotate 180; upside-down (180) -> 270.
        adb.physical_rotation = 90
        assert _pump_until(lambda: preview._rotation == 180, 2.0)
        adb.physical_rotation = 180
        assert _pump_until(lambda: preview._rotation == 270, 2.0)

        # If no accelerometer is available, fall back to display rotation.
        adb.physical_rotation = None
        adb.display_rotation = 90
        assert _pump_until(lambda: preview._rotation == 0, 2.0)
        adb.physical_rotation = 0
        adb.display_rotation = 0

        # Front camera (sensor 270) needs the extra 180° correction for the
        # scrcpy front stream, so tilt 0 -> rotate 90.
        front_index = h.window.camera_facing_combo.findData("front")
        h.window.camera_facing_combo.setCurrentIndex(front_index)
        assert _pump_until(lambda: len(h.sessions_for(SourceKind.CAMERA)) == 2)
        assert _pump_until(
            lambda: SourceKind.CAMERA in h.window._previews
            and h.window._previews[SourceKind.CAMERA]._rotation == 90,
            2.0,
        )

        # Manual rotation overrides the automatic orientation.
        preview = h.window._previews[SourceKind.CAMERA]
        manual_index = h.window.camera_rotation_combo.findData(180)
        h.window.camera_rotation_combo.setCurrentIndex(manual_index)
        assert _pump_until(lambda: preview._rotation == 180, 1.0)
        assert h.window._camera_settings().auto_rotation is False
    finally:
        h.close()


def test_choose_adb_path_button_persists_and_notes_restart(tmp_path, monkeypatch):
    _get_app()
    import phonecast.ui.main_window as mw

    adb = FakeAdb([], {})
    h = WindowHarness(tmp_path, adb)
    try:
        adb_file = tmp_path / "platform-tools" / "adb.exe"
        adb_file.parent.mkdir()
        adb_file.write_bytes(b"")
        messages = []

        class FakeFileDialog:
            @staticmethod
            def getOpenFileName(*args, **kwargs):
                return (str(adb_file), "adb.exe")

        class FakeMessageBox:
            @staticmethod
            def warning(*args, **kwargs):
                messages.append(("warning", args))

            @staticmethod
            def information(*args, **kwargs):
                messages.append(("information", args))

        monkeypatch.setattr(mw, "QFileDialog", FakeFileDialog)
        monkeypatch.setattr(mw, "QMessageBox", FakeMessageBox)
        h.window._on_choose_adb_path()
        assert h.store.get_adb_path() == str(adb_file)
        assert messages and messages[0][0] == "information"
        assert "restart" in messages[0][1][2].lower()
    finally:
        h.close()


class _Receiver(QObject):
    def __init__(self, bridge):
        super().__init__()
        self.bridge = bridge
        self.frames = []
        self.pcm_signals = 0

    def on_frame(self, kind):
        self.frames.append(self.bridge.take_latest_frame(kind))

    def on_pcm(self):
        self.pcm_signals += 1


def test_bridge_coalesces_frames_per_source_to_latest():
    app = _get_app()
    bridge = ControllerBridge()
    receiver = _Receiver(bridge)
    queued = Qt.ConnectionType.QueuedConnection
    bridge.frame_signal.connect(receiver.on_frame, queued)
    bridge.pcm_signal.connect(receiver.on_pcm, queued)

    frames = [object(), object(), object()]
    for frame in frames:
        bridge.on_frame(SourceKind.DISPLAY, frame)
    assert receiver.frames == []
    app.processEvents()
    assert receiver.frames == [frames[-1]]

    camera_frame = object()
    bridge.on_frame(SourceKind.CAMERA, camera_frame)
    next_display = object()
    bridge.on_frame(SourceKind.DISPLAY, next_display)
    app.processEvents()
    assert receiver.frames == [frames[-1], camera_frame, next_display]

    bridge.on_pcm(b"AAAA")
    bridge.on_pcm(b"BBBB")
    bridge.on_pcm(b"CCCC")
    app.processEvents()
    assert receiver.pcm_signals == 1
    assert bridge.drain_pcm() == b"AAAABBBBCCCC"
    bridge.on_pcm(b"DDDD")
    app.processEvents()
    assert receiver.pcm_signals == 2
    assert bridge.drain_pcm() == b"DDDD"
