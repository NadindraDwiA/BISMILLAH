"""Headless smoke tests for the Qt UI widgets (no MainWindow)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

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


def test_audio_output_append_and_stop() -> None:
    _get_app()
    output = AudioOutput()
    output.append(b"\x00" * 8)
    output.stop()
