"""PCM audio playback through the default system audio output."""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices

from phonecast.audio import PCM_FRAME_BYTES, PcmRingBuffer

_SAMPLE_RATE = 48000
_CHANNELS = 2
_RING_BYTES = 96000
_DEVICE_BUFFER_BYTES = 24000
_PUMP_INTERVAL_MS = 20
_PUMP_WRITE_BYTES = 19200


class AudioOutput(QObject):
    """Push-mode player for 48 kHz s16 stereo PCM.

    ``append`` is intended to be called on the GUI thread (forwarded from the
    controller through a queued signal).  The audio sink is created lazily on
    the first chunk; if no output device or format is available the player
    silently stays disabled so the rest of the UI keeps working.
    """

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ring = PcmRingBuffer(_RING_BYTES)
        self._sink: QAudioSink | None = None
        self._io = None
        self._timer: QTimer | None = None
        self._failed = False

    def append(self, pcm: bytes) -> None:
        if not pcm:
            return
        if not self._start():
            return
        self._ring.append(bytes(pcm))
        timer = self._timer
        if timer is not None and not timer.isActive():
            timer.start()

    def stop(self) -> None:
        timer = self._timer
        self._timer = None
        if timer is not None:
            try:
                timer.stop()
            except Exception:
                pass
            timer.deleteLater()
        sink = self._sink
        self._sink = None
        self._io = None
        if sink is not None:
            try:
                sink.stop()
            except Exception:
                pass
            try:
                sink.deleteLater()
            except Exception:
                pass
        self._ring.clear()
        self._failed = False

    # -------------------------------------------------------------- internals

    def _start(self) -> bool:
        if self._sink is not None:
            return True
        if self._failed:
            return False
        sink: QAudioSink | None = None
        try:
            device = QMediaDevices.defaultAudioOutput()
            if device is None or device.isNull():
                self._failed = True
                return False
            fmt = QAudioFormat()
            fmt.setSampleRate(_SAMPLE_RATE)
            fmt.setChannelCount(_CHANNELS)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            if not device.isFormatSupported(fmt):
                self._failed = True
                return False
            sink = QAudioSink(device, fmt)
            sink.setBufferSize(_DEVICE_BUFFER_BYTES)
            io = sink.start()
            if io is None:
                self._failed = True
                self._dispose_sink(sink)
                return False
            timer = QTimer(self)
            timer.setInterval(_PUMP_INTERVAL_MS)
            timer.timeout.connect(self._pump)
            self._sink = sink
            self._io = io
            self._timer = timer
            timer.start()
            return True
        except Exception:
            self._failed = True
            if sink is not None:
                self._dispose_sink(sink)
            return False

    def _dispose_sink(self, sink: QAudioSink) -> None:
        try:
            sink.stop()
        except Exception:
            pass
        try:
            sink.deleteLater()
        except Exception:
            pass

    def _disable(self) -> None:
        self.stop()
        self._failed = True

    def _pump(self) -> None:
        io = self._io
        sink = self._sink
        if io is None or sink is None:
            return
        available = self._ring.available
        if available <= 0:
            return
        limit = min(available, _PUMP_WRITE_BYTES)
        try:
            free = sink.bytesFree()
        except Exception:
            free = None
        if free is not None:
            if free <= 0:
                return
            limit = min(limit, int(free))
        limit = (limit // PCM_FRAME_BYTES) * PCM_FRAME_BYTES
        if limit <= 0:
            return
        data = self._ring.read(limit)
        if not data:
            return
        try:
            written = io.write(data)
        except Exception:
            self._disable()
            return
        if written is None or written < 0:
            self._disable()
            return
        if written == 0:
            self._ring.prepend(data)
            return
        if written < len(data):
            self._ring.prepend(data[written:])
