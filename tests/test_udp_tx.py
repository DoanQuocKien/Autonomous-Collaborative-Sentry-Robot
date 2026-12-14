import pytest

from common.protocol import decode_control
from sentry.net.udp_tx import UDPSender


class SocketStub:
    def __init__(self, *args):
        self.packets = []
        self.blocking = None
        self.closed = False
        self.busy = False

    def setblocking(self, value):
        self.blocking = value

    def sendto(self, data, address):
        if self.busy:
            raise BlockingIOError
        self.packets.append(({k: v for k, v in decode_control(data).items() if k != 'sid'}, address))   # the random session id is not part of what these tests check

    def close(self):
        self.closed = True


@pytest.fixture
def sender(monkeypatch):
    sock = SocketStub()
    monkeypatch.setattr("sentry.net.udp_tx.socket.socket", lambda *a: sock)
    now = [0.0]
    tx = UDPSender("127.0.0.1", 12345, 30, clock=lambda: now[0], key_path="")
    yield tx, sock, now
    tx.close(stop=False)


def test_rate_limit_no_catchup_and_wire_format(sender):
    tx, sock, now = sender
    assert sock.blocking is False
    assert tx.send(0.3, -0.2)
    now[0] = 0.02
    assert not tx.send(0.5, 0)
    now[0] = 0.04
    assert tx.send(0.5, 0)
    now[0] = 10  # scheduler stalled; one packet, no accumulated burst
    assert tx.send(0, 0.2)
    assert not tx.send(0, 0.2)
    assert [p[0]["seq"] for p in sock.packets] == [0, 1, 2]
    assert sock.packets[0] == ({"seq": 0, "v": 0.3, "w": -0.2}, ("127.0.0.1", 12345))


def test_busy_socket_drops_without_retry_backlog(sender):
    tx, sock, now = sender
    sock.busy = True
    assert not tx.send(0.3, 0)
    sock.busy = False
    assert not tx.send(0.3, 0)
    now[0] = 1
    assert tx.send(0, 0)
    assert tx.dropped == 1 and tx.sent == 1
    assert sock.packets[0][0]["seq"] == 1


def test_stop_bypasses_rate_limit_and_close_is_idempotent(sender):
    tx, sock, _ = sender
    tx.send(0.3, 0)
    tx.close()
    tx.close()
    assert sock.closed
    assert sock.packets[-1][0] == {"seq": 1, "v": 0.0, "w": 0.0}
    with pytest.raises(RuntimeError):
        tx.send(0, 0)


@pytest.mark.parametrize("v,w", [(float("nan"), 0), (0, float("inf")), (2, 0), (0, -2), (True, 0)])
def test_invalid_commands_do_not_reach_socket(sender, v, w):
    tx, sock, _ = sender
    with pytest.raises(ValueError):
        tx.send(v, w)
    assert not sock.packets


def test_numpy_scalars_and_rounding_overshoot_are_sent(sender):
    np = pytest.importorskip("numpy")
    tx, sock, now = sender
    assert tx.send(np.float32(0.5), np.float64(-0.25))
    now[0] = 1
    assert tx.send(1.0000001, -1.0000001)
    assert [p[0] for p in sock.packets] == [{"seq": 0, "v": 0.5, "w": -0.25}, {"seq": 1, "v": 1.0, "w": -1.0}]


def test_a_stop_is_never_dropped_by_the_rate_limiter(sender):
    """Audit 2026-11-12: send(0, 0) 20 ms after a command used to return False and send nothing; 12 call sites stop that way."""
    tx, sock, now = sender
    assert tx.send(0.5, 0.0)
    now[0] = 0.02                                   # inside the 33 ms period
    assert tx.send(0.0, 0.0), "the stop must go out"
    assert [p[0].get("v") for p in sock.packets] == [0.5, 0.0]
    now[0] = 0.03                                   # a repeated zero inside one period adds nothing and is skipped
    assert not tx.send(0.0, 0.0)
    now[0] = 0.04
    assert not tx.send(0.4, 0.0)                    # a motor command is still rate limited after a stop
    now[0] = 0.07
    assert tx.send(0.4, 0.0)


def test_signs_packets_when_a_key_file_exists(monkeypatch, tmp_path):
    sent = []
    sock = SocketStub()
    sock.sendto = lambda data, address: sent.append(data)
    monkeypatch.setattr("sentry.net.udp_tx.socket.socket", lambda *a: sock)
    (tmp_path / "control.key").write_bytes(b"0123456789abcdef\n")
    tx = UDPSender("127.0.0.1", 12345, 30, key_path=tmp_path / "control.key")
    assert tx.send(0.4, 0.0)
    m = decode_control(sent[0], b"0123456789abcdef")
    assert (m["seq"], m["v"], m["w"]) == (0, 0.4, 0.0) and isinstance(m["sid"], int)
    assert UDPSender("127.0.0.1", 12345, 30, key_path=tmp_path / "absent").key is None   # missing: unsigned, a keyed robot refuses it
