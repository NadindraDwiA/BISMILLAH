"""H.264 video decoding pipeline built on PyAV."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import av
import numpy as np

from phonecast.protocol import H264PacketMerger, MediaPacket, SessionInfo


@dataclass(frozen=True)
class VideoFrame:
    width: int
    height: int
    rgb: bytes


class VideoDecoder:
    """Decodes merged H.264 packets into RGB video frames."""

    def __init__(
        self,
        on_frame: Callable[[VideoFrame], None],
        codec_factory: Callable[[str], av.CodecContext] | None = None,
    ) -> None:
        self._on_frame = on_frame
        self._codec_factory = codec_factory or self._default_codec_factory
        self._merger = H264PacketMerger()
        self._codec: av.CodecContext | None = None
        self._codec_name = "h264"

    @staticmethod
    def _default_codec_factory(codec_name: str) -> av.CodecContext:
        return av.CodecContext.create(codec_name, "r")

    def reset(self, session: SessionInfo) -> None:
        self._codec = self._codec_factory(self._codec_name)
        self._merger = H264PacketMerger()

    def feed(self, packet: MediaPacket) -> None:
        merged = self._merger.feed(packet)
        if merged is None:
            return
        if self._codec is None:
            self._codec = self._codec_factory(self._codec_name)
        av_packet = av.Packet(merged.data)
        av_packet.pts = merged.pts
        if merged.keyframe:
            try:
                av_packet.is_keyframe = True
            except AttributeError:
                pass
        try:
            decoded = self._codec.decode(av_packet)
        except (BlockingIOError, av.error.InvalidDataError):
            return
        for frame in decoded:
            array = np.ascontiguousarray(frame.to_ndarray(format="rgb24"))
            width = getattr(frame, "width", None) or array.shape[1]
            height = getattr(frame, "height", None) or array.shape[0]
            self._on_frame(VideoFrame(width, height, array.tobytes()))
