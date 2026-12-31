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

import socket

class BlockingListener:
    def __init__(self):
        self.closed = False
        self._unblock = threading.Event()
    def getsockname(self): return ("127.0.0.1", 5555)
    def settimeout(self, t): pass
    def accept(self):
        self._unblock.wait(5.0)
        raise OSError("listener closed")
    def close(self):
        self.closed = True
        self._unblock.set()

class LoggedProc(FakeProc):
    def __init__(self, text):
        super().__init__()
        self.stdout = io.StringIO(text)

class ExitBeforeAcceptAdb(FakeAdb):
    def __init__(self):
        super().__init__()
        self.proc = LoggedProc("FATAL: server failed\n")
    def start_server(self, serial, device_jar, version, args):
        super().start_server(serial, device_jar, version, args)
        self.proc._done.set()
        return self.proc

def test_session_server_exit_before_accept_fails_fast_with_logs(tmp_path):
    adb = ExitBeforeAcceptAdb(); listener = BlockingListener()
    errors, ended = [], threading.Event()
    cbs = SessionCallbacks(on_error=errors.append, on_ended=ended.set)
    s = ScrcpySession(adb, "SER", ["video=true", "audio=true"], cbs,
                      server_jar=tmp_path / "srv", accept_timeout=15.0,
                      listener_factory=lambda: listener)
    s.start()
    assert ended.wait(2.0), "session did not fail fast on server exit"
    assert listener.closed
    assert errors and "FATAL: server failed" in errors[0]
    assert any(c[0] == "remove_reverse" for c in adb.calls)
    assert not s.is_running

VIDEO_INFO = b"h264" + struct.pack(">III", 0x80000000, 100, 200)

class SocketAdb:
    def __init__(self, video_payload=VIDEO_INFO, audio_payload=None,
                 close_after_send=False, log_text=""):
        self.calls = []
        self.proc = LoggedProc(log_text)
        self.video_payload = video_payload
        self.audio_payload = audio_payload
        self.close_after_send = close_after_send
        self.port = None
        self.clients = []
    def ensure_server(self, serial, local_jar, device_path):
        self.calls.append(("ensure", serial, device_path))
    def reverse(self, serial, sock, port):
        self.port = port
        self.calls.append(("reverse", serial, sock, port))
    def remove_reverse(self, serial, sock):
        self.calls.append(("remove_reverse", serial, sock))
    def start_server(self, serial, device_jar, version, args):
        self.calls.append(("start", serial, device_jar, version, list(args)))
        video = socket.create_connection(("127.0.0.1", self.port), timeout=2.0)
        self.clients.append(video)
        video.sendall(self.video_payload)
        if self.close_after_send:
            video.close()
        if self.audio_payload is not None:
            audio = socket.create_connection(("127.0.0.1", self.port), timeout=2.0)
            self.clients.append(audio)
            audio.sendall(self.audio_payload)
        return self.proc
    def close_clients(self):
        for c in self.clients:
            try: c.close()
            except OSError: pass

def test_session_stop_is_clean_idempotent_and_audio_disable_keeps_video(tmp_path):
    adb = SocketAdb(audio_payload=b"\x00\x00\x00\x00")
    errors, ended = [], threading.Event()
    ended_count = []
    def on_ended():
        ended_count.append(1); ended.set()
    cbs = SessionCallbacks(on_error=errors.append, on_ended=on_ended)
    s = ScrcpySession(adb, "SER", ["video=true", "audio=true"], cbs,
                      server_jar=tmp_path / "srv", accept_timeout=2.0)
    try:
        s.start()
        deadline = time.time() + 2.0
        while time.time() < deadline and not any(c[0] == "start" for c in adb.calls):
            time.sleep(0.01)
        time.sleep(0.15)  # let both reader threads run
        assert not errors, f"explicit audio disable must not error: {errors}"
        assert s.is_running
        s.stop()
        assert ended.wait(2.0)
        s.stop()
        assert len(ended_count) == 1
        assert errors == []
        assert not s.is_running
        assert any(c[0] == "remove_reverse" for c in adb.calls)
    finally:
        adb.close_clients()

def test_session_server_exit_while_running_reports_logs(tmp_path):
    adb = SocketAdb(log_text="boom: encoder died\n")
    errors, ended = [], threading.Event()
    cbs = SessionCallbacks(on_error=errors.append, on_ended=ended.set)
    s = ScrcpySession(adb, "SER", ["video=true", "audio=false"], cbs,
                      server_jar=tmp_path / "srv", accept_timeout=2.0)
    try:
        s.start()
        deadline = time.time() + 2.0
        while time.time() < deadline and not any(c[0] == "start" for c in adb.calls):
            time.sleep(0.01)
        time.sleep(0.1)
        assert s.is_running
        adb.proc._done.set()
        assert ended.wait(2.0), "session did not end on server exit"
        assert errors and "boom: encoder died" in errors[0]
        assert not s.is_running
    finally:
        adb.close_clients()

def test_session_unexpected_video_eof_ends_with_error(tmp_path):
    adb = SocketAdb(close_after_send=True)
    errors, ended = [], threading.Event()
    cbs = SessionCallbacks(on_error=errors.append, on_ended=ended.set)
    s = ScrcpySession(adb, "SER", ["video=true", "audio=false"], cbs,
                      server_jar=tmp_path / "srv", accept_timeout=2.0)
    try:
        s.start()
        assert ended.wait(2.0), "session did not end on video EOF"
        assert errors and errors[0]
        assert not s.is_running
    finally:
        adb.close_clients()
