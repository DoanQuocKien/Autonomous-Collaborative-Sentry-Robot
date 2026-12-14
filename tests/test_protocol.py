import pytest

from common import protocol as p


def test_control_roundtrip_and_clamp():
    assert p.decode_control(p.encode_control(3, 0.5, -0.25)) == {"seq": 3, "v": 0.5, "w": -0.25}
    msg = p.decode_control(p.encode_control(1, 5, -9))
    assert (msg["v"], msg["w"]) == (1.0, -1.0)


def test_signed_control_needs_the_right_key():
    key = b"0123456789abcdef"
    assert p.decode_control(p.encode_control(3, 0.5, -0.25, key), key) == {"seq": 3, "v": 0.5, "w": -0.25}
    assert p.decode_control(p.encode_control(4, 5, -9, key), key)["v"] == 1.0   # MAC over the sent values, clamp after
    for bad in (p.encode_control(3, 0.5, -0.25),                               # unsigned
                p.encode_control(3, 0.5, -0.25, b"another key 0123"),          # wrong key
                p.encode_control(3, 0.5, -0.25, key).replace(b"0.5", b"0.6"),  # tampered value
                p.encode_control(3, 0.5, -0.25, key).replace(b'"seq": 3', b'"seq": 4'),
                b'{"seq": 1, "v": 0, "w": 0, "mac": 5}', '{"seq": 1, "v": 0, "w": 0, "mac": "é"}'.encode()):
        with pytest.raises(ValueError):
            p.decode_control(bad, key)
    assert p.decode_control(p.encode_control(3, 0.5, -0.25, key)) == {"seq": 3, "v": 0.5, "w": -0.25}  # a keyless decoder ignores the MAC


@pytest.mark.parametrize("bad", [
    b"", b"\xff\xfe", b"[]", b"42", b'{"v": 0, "w": 0}',          # not JSON object / no seq
    b'{"seq": true, "v": 0, "w": 0}', b'{"seq": 1.5, "v": 0, "w": 0}',
    b'{"seq": 1, "v": NaN, "w": 0}', b'{"seq": 1, "v": Infinity, "w": 0}',
    b'{"seq": 1, "v": "1", "w": 0}', b'{"seq": 1, "v": 0}',
    b'{"seq": 1, "play": "guard_ready"}',                          # the robot play packet was removed (no speaker)
])
def test_decode_control_rejects(bad):
    with pytest.raises(ValueError):
        p.decode_control(bad)


def test_seq_filter():
    f = p.SeqFilter(quiet_s=1.0)
    assert f.accept(10, 0.0) and not f.accept(10, 0.1) and not f.accept(9, 0.2) and f.accept(11, 0.3)
    assert not f.accept(1, 0.4)        # stream is live: old seq is stale, not a restart


def test_seq_filter_accepts_restarted_sender_after_silence():
    f = p.SeqFilter(quiet_s=1.0)
    assert f.accept(500, 0.0)
    assert not f.accept(0, 0.9)        # within 1 s of the last packet: still stale
    assert f.accept(0, 2.5)            # silent > 1 s: sender restarted, seq starts over
    assert f.accept(1, 2.6) and not f.accept(1, 2.7)


def test_video_header_roundtrip_and_reject():
    h = p.decode_video_header(p.encode_video_header(4, 12.5, 640, 480))
    assert h == {"seq": 4, "t_cap": 12.5, "w": 640, "h": 480}
    with pytest.raises(ValueError):
        p.decode_video_header(b'{"seq": 1, "t_cap": NaN, "w": 640, "h": 480}')


def test_clock_roundtrip():
    assert p.decode_clock_request(p.encode_clock_request(1.25)) == 1.25
    assert p.decode_clock_reply(p.encode_clock_reply(1.25, 99.5)) == (1.25, 99.5)
    with pytest.raises(ValueError):
        p.decode_clock_request(b'{"t0": "x"}')


@pytest.mark.parametrize("decode,packet", [
    (p.decode_control, p.encode_control(1, 10 ** 400, 0)),
    (p.decode_video_header, p.encode_video_header(1, 10 ** 400, 640, 480)),
    (p.decode_clock_request, p.encode_clock_request(10 ** 400)),
    (p.decode_clock_reply, p.encode_clock_reply(0, 10 ** 400)),
], ids=["control", "video", "clock_request", "clock_reply"])
def test_oversized_numbers_are_invalid_packets(decode, packet):
    with pytest.raises(ValueError):
        decode(packet)


def test_seq_filter_refuses_a_huge_jump_while_the_stream_is_live():
    f = p.SeqFilter(quiet_s=1.0, max_jump=3000)
    assert f.accept(5, 0.0)
    assert not f.accept(10 ** 9, 0.1)  # one stray packet must not lock the real sender out
    assert f.accept(6, 0.2) and f.accept(3006, 0.3)
    assert f.accept(10 ** 9, 2.0)      # after a quiet second anything is a restart


def test_session_id_stops_a_recorded_earlier_run_from_taking_over_a_live_stream():
    """Audit 2026-12-09 S3: session 1 packets (seq up to 5000) replayed while session 2 is at seq 100 are refused; a restart after quiet is obeyed."""
    from common.protocol import SeqFilter, decode_control, encode_control
    key = b"k" * 16
    f = SeqFilter()
    old = [decode_control(encode_control(s, 0.5, 0.0, key, sid=111), key) for s in (101, 102)]
    assert f.accept(100, 10.0, 222) and f.accept(101, 10.03, 222)       # the live run (sid 222)
    assert not f.accept(old[0]["seq"] + 1, 10.04, old[0]["sid"])        # replay of run sid 111, MAC valid, refused
    assert f.accept(102, 10.06, 222)                                      # the live run is not locked out
    assert f.accept(5, 12.0, 333)                                         # a restarted laptop after 1 s of quiet
    with pytest.raises(ValueError):
        decode_control(encode_control(1, 0.5, 0.0, key, sid=1).replace(b'"sid": 1', b'"sid": 2'), key)   # the sid is covered by the MAC
