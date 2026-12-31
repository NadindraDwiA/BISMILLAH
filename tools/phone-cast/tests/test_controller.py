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
