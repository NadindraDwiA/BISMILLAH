import numpy as np
from phonecast.protocol import SessionInfo, MediaPacket
from phonecast.video import VideoDecoder, VideoFrame

class FakeAVFrame:
    def __init__(self, w, h, value):
        self._w, self._h, self._value = w, h, value
    def to_ndarray(self, format="rgb24"):
        return np.full((self._h, self._w, 3), self._value, dtype=np.uint8)

class FakeCodec:
    def __init__(self):
        self.packets = []
    def decode(self, packet):
        self.packets.append(packet)
        return [FakeAVFrame(2, 1, len(self.packets))]

def test_decode_emits_rgb_frame_and_merges_config():
    frames = []
    codec = FakeCodec()
    dec = VideoDecoder(frames.append, codec_factory=lambda name: codec)
    dec.reset(SessionInfo(2, 1))
    dec.feed(MediaPacket(0, False, True, b"cfg"))
    assert frames == []
    assert codec.packets == []
    dec.feed(MediaPacket(1, True, False, b"idr"))
    assert len(codec.packets) == 1
    assert bytes(codec.packets[0]) == b"cfgidr"
    assert frames == [VideoFrame(2, 1, bytes([1, 1, 1, 1, 1, 1]))]

def test_reset_drops_cached_config_and_continues():
    frames = []
    codec = FakeCodec()
    dec = VideoDecoder(frames.append, codec_factory=lambda name: codec)
    dec.reset(SessionInfo(2, 1))
    dec.feed(MediaPacket(0, False, True, b"cfg"))
    dec.reset(SessionInfo(1, 1))  # rotation / new session
    dec.feed(MediaPacket(1, True, False, b"idr2"))
    assert len(frames) == 1
    assert bytes(codec.packets[-1]) == b"idr2"

def test_real_pyav_codec_creation_for_h264_and_rotation_reset():
    frames = []
    dec = VideoDecoder(frames.append)  # real PyAV H.264 decoder must construct without error
    dec.reset(SessionInfo(640, 480))
    dec.reset(SessionInfo(480, 640))
