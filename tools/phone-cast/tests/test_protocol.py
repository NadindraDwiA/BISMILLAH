import io, struct, pytest
from phonecast.protocol import (
    ProtocolError, StreamDisabledError, SessionInfo, MediaPacket,
    read_codec_id, iter_video_packets, iter_audio_packets, H264PacketMerger,
)

def media_header(pts=0, size=0, config=False, key=False):
    flags = pts | (1 << 62 if config else 0) | (1 << 61 if key else 0)
    return struct.pack(">QI", flags, size)

def test_protocol_error_is_value_error():
    assert issubclass(ProtocolError, ValueError)

def test_read_codec_id():
    assert read_codec_id(io.BytesIO(b"h264")) == "h264"
    assert read_codec_id(io.BytesIO(b"opus")) == "opus"

def test_read_codec_id_accepts_scrcpy_nul_padded_ids():
    # scrcpy encodes 3-letter codec ids in the low 24 bits of a BE u32.
    assert read_codec_id(io.BytesIO(b"\x00aac")) == "aac"
    assert read_codec_id(io.BytesIO(b"\x00av1")) == "av1"
    assert read_codec_id(io.BytesIO(b"\x00vp8")) == "vp8"
    assert read_codec_id(io.BytesIO(b"\x00vp9")) == "vp9"
    assert read_codec_id(io.BytesIO(b"\x00raw")) == "raw"
    assert read_codec_id(io.BytesIO(b"flac")) == "flac"
    assert read_codec_id(io.BytesIO(b"h265")) == "h265"

def test_read_codec_id_disabled_and_error():
    with pytest.raises(StreamDisabledError) as e:
        read_codec_id(io.BytesIO(b"\x00\x00\x00\x00"))
    assert e.value.explicit is True
    with pytest.raises(StreamDisabledError) as e:
        read_codec_id(io.BytesIO(b"\x00\x00\x00\x01"))
    assert e.value.explicit is False

def test_read_codec_id_bad_input():
    with pytest.raises(ProtocolError):
        read_codec_id(io.BytesIO(b"xx"))
    with pytest.raises(ProtocolError):
        read_codec_id(io.BytesIO(b"abcd"))  # unknown codec

def test_iter_video_session_then_media():
    data = struct.pack(">III", 0x80000001, 1920, 1080) + media_header(100, 3, key=True) + b"abc" + media_header(200, 2) + b"xy"
    items = list(iter_video_packets(io.BytesIO(data)))
    assert items[0] == SessionInfo(1920, 1080, True)
    assert items[1] == MediaPacket(100, True, False, b"abc")
    assert items[2] == MediaPacket(200, False, False, b"xy")

def test_iter_video_config_packet():
    data = media_header(0, 4, config=True) + b"sps!"
    assert list(iter_video_packets(io.BytesIO(data))) == [MediaPacket(0, False, True, b"sps!")]

def test_iter_video_rejects_bad_size():
    with pytest.raises(ProtocolError):
        list(iter_video_packets(io.BytesIO(media_header(0, 0))))
    with pytest.raises(ProtocolError):
        list(iter_video_packets(io.BytesIO(media_header(0, 64 * 1024 * 1024 + 1))))

def test_iter_video_truncated_payload():
    with pytest.raises(ProtocolError):
        list(iter_video_packets(io.BytesIO(media_header(0, 5) + b"ab")))

def test_iter_video_empty_eof_is_clean_end():
    assert list(iter_video_packets(io.BytesIO(b""))) == []

def test_iter_audio_packets():
    data = media_header(48, 2) + b"ok" + media_header(96, 1, config=True) + b"c"
    assert list(iter_audio_packets(io.BytesIO(data))) == [
        MediaPacket(48, False, False, b"ok"), MediaPacket(96, False, True, b"c")]

def test_iter_audio_rejects_session_header():
    with pytest.raises(ProtocolError):
        list(iter_audio_packets(io.BytesIO(struct.pack(">III", 0x80000000, 1920, 1080))))

def test_merger_prepends_config_to_keyframes_only():
    m = H264PacketMerger()
    assert m.feed(MediaPacket(0, False, True, b"CFG")) is None
    assert m.feed(MediaPacket(10, True, False, b"IDR")) == MediaPacket(10, True, False, b"CFGIDR")
    assert m.feed(MediaPacket(20, False, False, b"P")) == MediaPacket(20, False, False, b"P")
    assert m.feed(MediaPacket(0, False, True, b"CFG2")) is None
    assert m.feed(MediaPacket(30, True, False, b"IDR2")) == MediaPacket(30, True, False, b"CFG2IDR2")

def test_merger_keyframe_without_config():
    m = H264PacketMerger()
    assert m.feed(MediaPacket(5, True, False, b"IDR")) == MediaPacket(5, True, False, b"IDR")
