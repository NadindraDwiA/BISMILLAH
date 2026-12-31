from phonecast.protocol import MediaPacket
from phonecast.audio import PcmRingBuffer, AudioDecoder

def test_ring_buffer_fifo_and_read_limit():
    buf = PcmRingBuffer(max_bytes=16)
    buf.append(b"aaaa"); buf.append(b"bbbb")
    assert buf.available == 8
    assert buf.read(4) == b"aaaa"
    assert buf.read(100) == b"bbbb"
    assert buf.available == 0 and buf.read(4) == b""

def test_ring_buffer_overflow_drops_oldest_whole_frames():
    buf = PcmRingBuffer(max_bytes=12)  # 3 frames of 4 bytes (s16 stereo)
    buf.append(b"AAAA"); buf.append(b"BBBB")
    buf.append(b"CCCC"); buf.append(b"DDDD")  # 16 > 12 -> drop AAAA
    assert buf.available == 12
    assert buf.read(100) == b"BBBBCCCCDDDD"

def test_ring_buffer_unaligned_append_drops_to_frame_boundary():
    buf = PcmRingBuffer(max_bytes=10)
    buf.append(b"123456")  # 6 ok
    buf.append(b"789012")  # 12 > 10 -> drop 4 bytes -> 8 bytes remain
    assert buf.available == 8 and buf.read(100) == b"56789012"

def test_ring_buffer_clear():
    buf = PcmRingBuffer(max_bytes=8); buf.append(b"abcd"); buf.clear()
    assert buf.available == 0


def test_ring_buffer_prepend_restores_front_and_trims_newest():
    buf = PcmRingBuffer(max_bytes=12)
    buf.append(b"CCCCDDDD")
    buf.prepend(b"AAAABBBB")
    assert buf.available == 12
    assert buf.read(100) == b"AAAABBBBCCCC"
    # Prepend that exceeds capacity keeps the prepended (older) bytes.
    buf = PcmRingBuffer(max_bytes=8)
    buf.append(b"CCCCDDDD")
    buf.prepend(b"AAAABBBB")
    assert buf.read(100) == b"AAAABBBB"

import numpy as np

class FakeAudioFrame:
    def __init__(self, data): self._data = data
    def to_ndarray(self): return self._data

class FakeResampler:
    def resample(self, frame):
        return [FakeAudioFrame(np.array([1, 2], dtype=np.int16))]

class FakeAudioCodec:
    def __init__(self): self.pts = []; self.extradata = b""
    def decode(self, packet):
        self.pts.append(packet)
        return [FakeAudioFrame(np.array([0, 0], dtype=np.int16))]

def test_audio_decoder_forwards_pcm_and_config():
    out = []
    dec = AudioDecoder(out.append, codec_factory=lambda name: FakeAudioCodec(),
                       resampler_factory=lambda: FakeResampler())
    dec.set_config(MediaPacket(0, False, True, b"OpusHead"))
    dec.decode(MediaPacket(48, False, False, b"pkt"))
    assert out == [b"\x01\x00\x02\x00"]

def test_audio_decoder_ignores_invalid_packet_and_continues():
    import av
    class FlakyCodec:
        def __init__(self): self.calls = 0; self.extradata = b""
        def decode(self, packet):
            self.calls += 1
            if self.calls == 1:
                raise av.error.InvalidDataError(1, "bad packet")
            return [FakeAudioFrame(np.array([1, 2], dtype=np.int16))]
    codec = FlakyCodec()
    out = []
    dec = AudioDecoder(out.append, codec_factory=lambda name: codec,
                       resampler_factory=lambda: FakeResampler())
    dec.decode(MediaPacket(0, False, False, b"bad"))
    assert out == []
    dec.decode(MediaPacket(48, False, False, b"good"))
    assert out == [b"\x01\x00\x02\x00"]


def test_real_aac_stream_with_config_decodes_to_non_silent_pcm():
    import av

    enc = av.CodecContext.create("aac", "w")
    enc.sample_rate = 48000
    enc.layout = "stereo"
    enc.format = "fltp"
    enc.bit_rate = 128000
    enc.open()
    packets = []
    for i in range(4):
        t = (np.arange(1024) + i * 1024) / 48000.0
        sig = (0.4 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        arr = np.ascontiguousarray(np.stack([sig, sig], axis=0))
        frame = av.AudioFrame.from_ndarray(arr, format="fltp", layout="stereo")
        frame.sample_rate = 48000
        frame.pts = i * 1024
        packets.extend(enc.encode(frame))
    packets.extend(enc.encode())
    assert enc.extradata

    out = []
    dec = AudioDecoder(out.append, codec_name="aac")
    dec.set_config(bytes(enc.extradata))
    for p in packets:
        dec.decode(MediaPacket(p.pts or 0, False, False, bytes(p)))

    pcm = b"".join(out)
    assert len(pcm) > 0 and len(pcm) % 4 == 0
    samples = np.frombuffer(pcm, dtype="<i2")
    assert int(np.abs(samples.astype(np.int32)).max()) > 0
