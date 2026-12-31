"""Headless smoke tests for the Qt UI widgets (no MainWindow)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

from PySide6.QtWidgets import QApplication

import phonecast.__main__ as entry
from phonecast.settings import SettingsStore
from phonecast.ui.audio_output import AudioOutput
from phonecast.ui.preview_window import PreviewWindow
from phonecast.video import VideoFrame

_APP: QApplication | None = None


def _get_app() -> QApplication:
    global _APP
    _APP = QApplication.instance() or QApplication([])
    return _APP


def test_preview_window_set_frame_and_rotation() -> None:
    _get_app()
    window = PreviewWindow()
    window.set_frame(VideoFrame(2, 1, b"\x00" * 6))
    window.set_rotation(90)
    window.close()


def test_preview_window_refits_when_orientation_changes() -> None:
    _get_app()
    window = PreviewWindow()
    window.resize(400, 900)
    portrait = VideoFrame(862, 1920, bytes(862 * 1920 * 3))
    landscape = VideoFrame(1920, 862, bytes(1920 * 862 * 3))

    window.set_frame(portrait)
    assert window.height() > window.width()
    assert abs(window.width() / window.height() - 862 / 1920) < 0.05
    portrait_width = window.width()

    window.set_frame(landscape)
    assert window.width() > window.height()
    assert abs(window.width() / window.height() - 1920 / 862) < 0.05
    assert window.width() > portrait_width

    window.set_frame(portrait)
    assert window.height() > window.width()
    assert abs(window.width() / window.height() - 862 / 1920) < 0.05
    window.close()


def test_preview_window_native_1to1_matches_frame_pixels(monkeypatch) -> None:
    _get_app()
    window = PreviewWindow(native_size=True)
    # Pretend the screen is big enough for exact 1:1 windows.
    monkeypatch.setattr(window, "_available_size", lambda: (4000, 4000))
    window.set_frame(VideoFrame(862, 1920, bytes(862 * 1920 * 3)))
    assert (window.width(), window.height()) == (862, 1920)
    window.set_frame(VideoFrame(1920, 862, bytes(1920 * 862 * 3)))
    assert (window.width(), window.height()) == (1920, 862)

    window.set_frame(VideoFrame(1920, 1080, bytes(1920 * 1080 * 3)))
    assert (window.width(), window.height()) == (1920, 1080)
    window.set_rotation(90)
    assert (window.width(), window.height()) == (1080, 1920)

    # Switching back to fit-to-screen mode releases the fixed 1:1 size.
    window.set_native_size(False)
    assert window.minimumWidth() == 320 and window.maximumWidth() > 2000
    window.close()


def test_preview_window_fit_fraction_and_display_mode() -> None:
    _get_app()
    window = PreviewWindow(native_size=False, fit_fraction=0.8)
    window.set_frame(VideoFrame(1920, 1080, bytes(1920 * 1080 * 3)))
    screen = window.screen() or QApplication.primaryScreen()
    geometry = screen.availableGeometry()
    assert window.width() <= int(geometry.width() * 0.8) + 2
    assert window.height() <= int(geometry.height() * 0.8) + 2
    assert abs(window.width() / window.height() - 1920 / 1080) < 0.05
    assert window.maximumWidth() > geometry.width()

    window.set_display_mode(native_size=True, fit_fraction=0.8)
    assert window.minimumSize() == window.maximumSize()
    assert window.width() <= geometry.width()
    assert window.height() <= geometry.height()

    window.set_display_mode(native_size=False, fit_fraction=0.8)
    assert window.maximumWidth() > geometry.width()
    assert window.width() <= int(geometry.width() * 0.8) + 2
    window.close()


def test_preview_window_native_respects_dpi_and_screen_limits(monkeypatch) -> None:
    _get_app()
    # 125% Windows scaling: logical window is frame pixels / 1.25.
    assert PreviewWindow._native_logical_size(1920, 1080, 1.25, (4000, 4000)) == (1536, 864)
    # Frame larger than the available screen is scaled down, never oversized.
    lw, lh = PreviewWindow._native_logical_size(862, 1920, 1.0, (1536, 864))
    assert lw <= 1536 - 16 and lh <= 864 - 40
    assert abs(lw / lh - 862 / 1920) < 0.02

    window = PreviewWindow(native_size=True)
    window.set_frame(VideoFrame(1920, 1080, bytes(1920 * 1080 * 3)))
    screen = window.screen() or QApplication.primaryScreen()
    geometry = screen.availableGeometry()
    assert window.width() <= geometry.width()
    assert window.height() <= geometry.height()
    assert window.minimumSize() == window.maximumSize()
    window.close()


def test_preview_window_refits_when_rotation_changes() -> None:
    _get_app()
    window = PreviewWindow()
    window.resize(600, 340)
    window.set_frame(VideoFrame(1920, 1080, bytes(1920 * 1080 * 3)))
    assert window.width() > window.height()

    window.set_rotation(90)
    assert window.height() > window.width()
    assert abs(window.width() / window.height() - 1080 / 1920) < 0.05

    window.set_rotation(0)
    assert window.width() > window.height()
    assert abs(window.width() / window.height() - 1920 / 1080) < 0.05
    window.close()


def test_preview_window_clamps_portrait_frame_to_screen() -> None:
    _get_app()
    width, height = PreviewWindow._fit_size(862, 1920, 480, 1920 * 0.85, 1080 * 0.85)
    assert width <= int(1920 * 0.85)
    assert height <= int(1080 * 0.85)
    assert abs(width / height - 862 / 1920) < 0.02

    window = PreviewWindow()
    screen = window.screen() or QApplication.primaryScreen()
    geometry = screen.availableGeometry()
    window.set_frame(VideoFrame(862, 1920, bytes(862 * 1920 * 3)))
    assert window.height() <= max(240, int(geometry.height() * 0.85))
    assert window.width() <= max(320, int(geometry.width() * 0.85))
    window.close()


class _FakeSink:
    def __init__(self, free: int) -> None:
        self._free = free

    def bytesFree(self) -> int:
        return self._free


class _FakeIO:
    def __init__(self, writes: list[int]) -> None:
        self._writes = list(writes)
        self.calls: list[bytes] = []

    def write(self, data: bytes) -> int:
        self.calls.append(bytes(data))
        if self._writes:
            return self._writes.pop(0)
        return len(data)


def test_audio_output_pump_aligns_writes_and_handles_partial_or_zero() -> None:
    _get_app()
    output = AudioOutput()

    # Free space limits the chunk and is rounded down to whole PCM frames.
    output._ring.append(b"AAAABBBB")
    output._sink = _FakeSink(free=5)
    output._io = _FakeIO([])
    output._pump()
    assert output._io.calls == [b"AAAA"]
    assert output._ring.read(100) == b"BBBB"

    # Partial write returns the unwritten tail to the front of the ring.
    output._ring.append(b"CCCCDDDDEEEE")
    output._sink = _FakeSink(free=9999)
    output._io = _FakeIO([4])
    output._pump()
    assert output._io.calls == [b"CCCCDDDDEEEE"]
    assert output._ring.read(100) == b"DDDDEEEE"

    # Zero-byte write does not drop or duplicate data.
    output._ring.append(b"FFFFGGGG")
    output._io = _FakeIO([0])
    output._pump()
    assert output._ring.read(100) == b"FFFFGGGG"


def test_adb_path_prompt_saves_valid_choice(tmp_path: Path, monkeypatch) -> None:
    store = SettingsStore(tmp_path / "settings.json")
    adb_file = tmp_path / "adb.exe"
    adb_file.write_bytes(b"")
    calls = []

    class FakeMessageBox:
        @staticmethod
        def information(*args, **kwargs):
            calls.append(("information", args))

        @staticmethod
        def critical(*args, **kwargs):
            calls.append(("critical", args))

    class FakeFileDialog:
        @staticmethod
        def getOpenFileName(*args, **kwargs):
            return (str(adb_file), "adb.exe")

    monkeypatch.setattr(entry, "QMessageBox", FakeMessageBox)
    monkeypatch.setattr(entry, "QFileDialog", FakeFileDialog)
    assert entry._prompt_for_adb_path(store) == adb_file
    assert store.get_adb_path() == str(adb_file)
    assert calls and calls[0][0] == "information"


def test_adb_path_prompt_cancel_shows_critical_and_does_not_save(
    tmp_path: Path, monkeypatch
) -> None:
    store = SettingsStore(tmp_path / "settings.json")
    calls = []

    class FakeMessageBox:
        @staticmethod
        def information(*args, **kwargs):
            pass

        @staticmethod
        def critical(*args, **kwargs):
            calls.append(args)

    class FakeFileDialog:
        @staticmethod
        def getOpenFileName(*args, **kwargs):
            return ("", "")

    monkeypatch.setattr(entry, "QMessageBox", FakeMessageBox)
    monkeypatch.setattr(entry, "QFileDialog", FakeFileDialog)
    assert entry._prompt_for_adb_path(store) is None
    assert store.get_adb_path() == ""
    assert calls
