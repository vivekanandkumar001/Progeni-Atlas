"""Phase 2 - agent wire protocol and sequence window.

Pure unit tests: no server, no Mongo, no network.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime import protocol as proto  # noqa: E402
from agent_runtime.session import SeqWindow  # noqa: E402

PCM = b"\x00\x01" * proto.FRAME_SAMPLES  # 20 ms of PCM16


def test_frame_roundtrip():
    raw = proto.encode_audio_frame(proto.KIND_AUDIO_IN, 7, PCM, ts_ms=1234)
    frame = proto.decode_audio_frame(raw)
    assert frame.kind == proto.KIND_AUDIO_IN
    assert frame.seq == 7
    assert frame.ts_ms == 1234
    assert frame.pcm == PCM
    assert frame.samples == proto.FRAME_SAMPLES
    assert len(raw) == proto.HEADER_BYTES + proto.FRAME_BYTES


def test_frame_rejects_bad_input():
    with pytest.raises(proto.ProtocolError):
        proto.encode_audio_frame(99, 0, PCM)
    with pytest.raises(proto.ProtocolError):
        proto.encode_audio_frame(proto.KIND_AUDIO_IN, 0, b"")
    with pytest.raises(proto.ProtocolError):
        proto.encode_audio_frame(proto.KIND_AUDIO_IN, 0, b"\x00")
    with pytest.raises(proto.ProtocolError):
        proto.encode_audio_frame(proto.KIND_AUDIO_IN, -1, PCM)
    with pytest.raises(proto.ProtocolError):
        proto.encode_audio_frame(proto.KIND_AUDIO_IN, 0, b"\x00" * (proto.MAX_FRAME_BYTES + 2))


def test_decode_rejects_truncated_and_bad_version():
    raw = proto.encode_audio_frame(proto.KIND_AUDIO_IN, 0, PCM)
    with pytest.raises(proto.ProtocolError):
        proto.decode_audio_frame(raw[:5])
    bad = bytearray(raw)
    bad[1] = 99  # version byte
    with pytest.raises(proto.ProtocolError):
        proto.decode_audio_frame(bytes(bad))


def test_control_parse():
    msg = proto.parse_control('{"type":"playback_ack","utterance_id":2,"seq":9}')
    assert isinstance(msg, proto.PlaybackAck)
    assert msg.seq == 9
    with pytest.raises(proto.ProtocolError):
        proto.parse_control("not json")
    with pytest.raises(proto.ProtocolError):
        proto.parse_control('{"type":"nope"}')
    with pytest.raises(proto.ProtocolError):
        proto.parse_control('{"type":"playback_ack"}')


def test_seq_window_in_order_and_duplicates():
    window = SeqWindow(reorder_window=8)
    assert window.accept(0) is True
    assert window.accept(1) is True
    assert window.accept(1) is False
    assert window.duplicates == 1
    assert window.ack == 1


def test_seq_window_reorders_within_window():
    window = SeqWindow(reorder_window=8)
    assert window.accept(0) is True
    assert window.accept(2) is False  # buffered
    assert window.accept(1) is True
    assert window.ack == 2  # draining buffered 2
    assert window.pending == set()


def test_seq_window_gap_resync_counts_gap():
    window = SeqWindow(reorder_window=2)
    assert window.accept(0) is True
    assert window.accept(10) is True  # too far ahead -> resync
    assert window.gaps == 1
    assert window.ack == 10
    assert window.accept(9) is False  # older than expected
    assert window.duplicates == 1
