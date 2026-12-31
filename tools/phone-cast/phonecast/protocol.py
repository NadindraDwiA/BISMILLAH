"""Scrcpy stream protocol parsing and H.264 packet merging."""

from __future__ import annotations

import struct
from dataclasses import dataclass, replace
from typing import BinaryIO, Iterator

MAX_PACKET_SIZE = 64 * 1024 * 1024

PACKET_FLAG_SESSION = 1 << 63
PACKET_FLAG_CONFIG = 1 << 62
PACKET_FLAG_KEY_FRAME = 1 << 61
_PACKET_PTS_MASK = (1 << 61) - 1

KNOWN_CODECS = frozenset({"h264", "h265", "av1", "vp8", "vp9", "opus", "aac", "flac", "raw"})

# scrcpy sends the codec id as a big-endian u32: 4 ASCII chars, or 3 chars
# right-aligned with a leading NUL for av1/vp8/vp9/aac/raw (e.g. 0x00616163).
CODEC_ID_NAMES: dict[int, str] = {
    0x68323634: "h264",
    0x68323635: "h265",
    0x00617631: "av1",
    0x00767038: "vp8",
    0x00767039: "vp9",
    0x6F707573: "opus",
    0x00616163: "aac",
    0x666C6163: "flac",
    0x00726177: "raw",
}

_HEADER_SIZE = 12


class ProtocolError(ValueError):
    """Raised when the scrcpy stream is malformed or truncated."""


class StreamDisabledError(Exception):
    """Raised when a stream is disabled (explicitly or by configuration error)."""

    def __init__(self, explicit: bool) -> None:
        super().__init__(
            "stream disabled by client" if explicit else "codec configuration error"
        )
        self.explicit = explicit


@dataclass(frozen=True)
class SessionInfo:
    width: int
    height: int
    client_resized: bool = False


@dataclass(frozen=True)
class MediaPacket:
    pts: int
    keyframe: bool
    config: bool
    data: bytes


def _read_exact(stream: BinaryIO, n: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < n:
        chunk = stream.read(n - len(chunks))
        if not chunk:
            raise ProtocolError("truncated")
        chunks.extend(chunk)
    return bytes(chunks)


def _read_header(stream: BinaryIO) -> bytes | None:
    first = stream.read(1)
    if not first:
        return None
    return first + _read_exact(stream, _HEADER_SIZE - 1)


def read_codec_id(stream: BinaryIO) -> str:
    raw = _read_exact(stream, 4)
    value = struct.unpack(">I", raw)[0]
    if value == 0:
        raise StreamDisabledError(True)
    if value == 1:
        raise StreamDisabledError(False)
    codec = CODEC_ID_NAMES.get(value)
    if codec is None:
        raise ProtocolError(f"unknown codec id: {raw!r}")
    return codec


def _read_media_packet(header: bytes, stream: BinaryIO) -> MediaPacket:
    flags, size = struct.unpack(">QI", header)
    if not 1 <= size <= MAX_PACKET_SIZE:
        raise ProtocolError(f"invalid packet size: {size}")
    data = _read_exact(stream, size)
    return MediaPacket(
        pts=flags & _PACKET_PTS_MASK,
        keyframe=bool(flags & PACKET_FLAG_KEY_FRAME),
        config=bool(flags & PACKET_FLAG_CONFIG),
        data=data,
    )


def iter_video_packets(stream: BinaryIO) -> Iterator[SessionInfo | MediaPacket]:
    while True:
        header = _read_header(stream)
        if header is None:
            return
        if header[0] & 0x80:
            width, height = struct.unpack(">II", header[4:12])
            yield SessionInfo(width, height, bool(header[3] & 1))
        else:
            yield _read_media_packet(header, stream)


def iter_audio_packets(stream: BinaryIO) -> Iterator[MediaPacket]:
    while True:
        header = _read_header(stream)
        if header is None:
            return
        if header[0] & 0x80:
            raise ProtocolError("unexpected session header in audio stream")
        yield _read_media_packet(header, stream)


class H264PacketMerger:
    """Stores the last H.264 config packet and prepends it to keyframes."""

    def __init__(self) -> None:
        self._config: bytes | None = None

    def feed(self, packet: MediaPacket) -> MediaPacket | None:
        if packet.config:
            self._config = packet.data
            return None
        if packet.keyframe and self._config is not None:
            return replace(packet, data=self._config + packet.data)
        return packet
