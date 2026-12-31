"""Audio decoding pipeline and bounded PCM ring buffer."""

from __future__ import annotations

from typing import Callable

import av

from phonecast.protocol import MediaPacket

PCM_FRAME_BYTES = 4  # s16 stereo


class PcmRingBuffer:
    """Bounded FIFO of PCM bytes kept aligned to whole s16 stereo frames."""

    def __init__(self, max_bytes: int = 96000) -> None:
        self._max_bytes = max_bytes
        self._buffer = bytearray()

    @property
    def available(self) -> int:
        return len(self._buffer)

    def append(self, data: bytes) -> None:
        self._buffer.extend(data)
        if len(self._buffer) > self._max_bytes:
            drop = len(self._buffer) - self._max_bytes
            drop = ((drop + PCM_FRAME_BYTES - 1) // PCM_FRAME_BYTES) * PCM_FRAME_BYTES
            del self._buffer[:drop]

    def read(self, max_bytes: int) -> bytes:
        count = min(len(self._buffer), max(0, max_bytes))
        data = bytes(self._buffer[:count])
        del self._buffer[:count]
        return data

    def prepend(self, data: bytes) -> None:
        """Return unwritten data to the front, trimming newest bytes if full."""
        if not data:
            return
        self._buffer[0:0] = data
        excess = len(self._buffer) - self._max_bytes
        if excess > 0:
            del self._buffer[-excess:]

    def clear(self) -> None:
        self._buffer.clear()


class AudioDecoder:
    """Decodes compressed audio packets into 48 kHz s16 stereo PCM chunks."""

    def __init__(
        self,
        on_pcm: Callable[[bytes], None],
        codec_name: str = "opus",
        codec_factory: Callable[[str], av.CodecContext] | None = None,
        resampler_factory: Callable[[], av.AudioResampler] | None = None,
    ) -> None:
        self._on_pcm = on_pcm
        self._codec_name = codec_name
        self._codec_factory = codec_factory or self._default_codec_factory
        self._resampler_factory = resampler_factory or self._default_resampler_factory
        self._codec: av.CodecContext | None = None
        self._resampler: av.AudioResampler | None = None

    @staticmethod
    def _default_codec_factory(codec_name: str) -> av.CodecContext:
        return av.CodecContext.create(codec_name, "r")

    @staticmethod
    def _default_resampler_factory() -> av.AudioResampler:
        return av.AudioResampler(format="s16", layout="stereo", rate=48000)

    def set_config(self, data: bytes | MediaPacket) -> None:
        if hasattr(data, "data"):
            data = data.data
        extradata = bytes(data)
        self._codec = self._codec_factory(self._codec_name)
        try:
            self._codec.extradata = extradata
        except AttributeError:
            pass

    def decode(self, packet: MediaPacket) -> None:
        if self._codec is None:
            self._codec = self._codec_factory(self._codec_name)
        if self._resampler is None:
            self._resampler = self._resampler_factory()
        av_packet = av.Packet(packet.data)
        av_packet.pts = packet.pts
        try:
            frames = self._codec.decode(av_packet)
        except (BlockingIOError, av.error.InvalidDataError):
            return
        for frame in frames:
            resampled = self._resampler.resample(frame)
            for out_frame in resampled:
                pcm = out_frame.to_ndarray().astype("<i2").tobytes()
                self._on_pcm(pcm)
