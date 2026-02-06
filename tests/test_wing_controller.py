"""Tests for the WingController (using a mock UDP socket)."""

from __future__ import annotations

import socket
from unittest.mock import MagicMock, patch

import pytest

from vault.wing.controller import WING_DISCOVERY, WingController, WingInfo
from vault.wing.osc import OscMessage


class FakeSocket:
    """Minimal mock of socket.socket for testing WingController."""

    def __init__(self):
        self.sent: list[tuple[bytes, tuple[str, int]]] = []
        self._recv_queue: list[tuple[bytes, tuple[str, int]]] = []
        self._timeout = None
        self._closed = False

    def settimeout(self, t):
        self._timeout = t

    def setsockopt(self, *args):
        pass

    def sendto(self, data: bytes, addr: tuple[str, int]):
        self.sent.append((data, addr))

    def recvfrom(self, bufsize: int) -> tuple[bytes, tuple[str, int]]:
        if not self._recv_queue:
            raise socket.timeout("timed out")
        return self._recv_queue.pop(0)

    def enqueue_response(self, data: bytes, addr: tuple[str, int] = ("192.168.1.100", 2223)):
        self._recv_queue.append((data, addr))

    def fileno(self):
        return 99

    def close(self):
        self._closed = True


@pytest.fixture
def fake_sock():
    return FakeSocket()


@pytest.fixture
def ctrl(fake_sock):
    """Create a WingController with a pre-injected fake socket in connected state."""
    c = WingController(ip="192.168.1.100")
    c._sock = fake_sock
    c._connected = True
    return c


class TestConnection:
    def test_connect_success(self, fake_sock):
        # Prepare a handshake response
        resp = OscMessage("/info").add_string("WING").add_string("3.0.6").add_string("MyWing")
        fake_sock.enqueue_response(resp.encode())

        with patch("socket.socket", return_value=fake_sock):
            ctrl = WingController(ip="192.168.1.100")
            info = ctrl.connect()

        assert ctrl.connected
        assert info.ip == "192.168.1.100"
        assert info.model == "WING"
        assert info.firmware == "3.0.6"
        assert info.name == "MyWing"

        # Should have sent WING? discovery
        assert len(fake_sock.sent) == 1
        assert fake_sock.sent[0][0] == WING_DISCOVERY

    def test_connect_timeout(self, fake_sock):
        # No response queued -> timeout
        with patch("socket.socket", return_value=fake_sock):
            ctrl = WingController(ip="192.168.1.100")
            with pytest.raises(ConnectionError, match="No response"):
                ctrl.connect()

        assert not ctrl.connected

    def test_close(self, ctrl, fake_sock):
        assert ctrl.connected
        ctrl.close()
        assert not ctrl.connected
        assert fake_sock._closed

    def test_ensure_connected_raises(self):
        ctrl = WingController(ip="192.168.1.100")
        with pytest.raises(ConnectionError, match="Not connected"):
            ctrl._ensure_connected()


class TestFaderControl:
    def test_set_fader(self, ctrl, fake_sock):
        ctrl.set_fader("/ch/1", 0.75)

        assert len(fake_sock.sent) == 1
        data = fake_sock.sent[0][0]
        msg = OscMessage.decode(data)
        assert msg.address == "/ch/1/fdr"
        assert msg.args[0][0] == "f"
        assert abs(msg.args[0][1] - 0.75) < 1e-6

    def test_set_fader_clamped(self, ctrl, fake_sock):
        ctrl.set_fader("/ch/1", 1.5)  # Should clamp to 1.0
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert abs(msg.args[0][1] - 1.0) < 1e-6

        ctrl.set_fader("/ch/1", -0.5)  # Should clamp to 0.0
        msg = OscMessage.decode(fake_sock.sent[1][0])
        assert abs(msg.args[0][1] - 0.0) < 1e-6

    def test_set_fader_db(self, ctrl, fake_sock):
        ctrl.set_fader_db("/ch/1", -6.0)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/ch/1/fdr"
        assert msg.args[0] == ("s", "-6.0")

    def test_set_bus_fader(self, ctrl, fake_sock):
        ctrl.set_fader("/bus/3", 0.5)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/bus/3/fdr"

    def test_set_main_fader(self, ctrl, fake_sock):
        ctrl.set_fader("/main/1", 0.8)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/main/1/fdr"

    def test_get_fader(self, ctrl, fake_sock):
        # Queue a response
        resp = OscMessage("/ch/1/fdr").add_string("-3.0").add_float(0.7).add_float(-3.0)
        fake_sock.enqueue_response(resp.encode())

        with patch("vault.wing.controller.select") as mock_select:
            mock_select.select.return_value = ([fake_sock], [], [])
            result = ctrl.get_fader("/ch/1")

        assert result is not None
        assert abs(result - 0.7) < 1e-6


class TestMuteControl:
    def test_set_mute_on(self, ctrl, fake_sock):
        ctrl.set_mute("/ch/1", True)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/ch/1/mute"
        assert msg.args[0] == ("i", 1)

    def test_set_mute_off(self, ctrl, fake_sock):
        ctrl.set_mute("/ch/1", False)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.args[0] == ("i", 0)

    def test_get_mute(self, ctrl, fake_sock):
        resp = OscMessage("/ch/1/mute").add_int(1)
        fake_sock.enqueue_response(resp.encode())

        with patch("vault.wing.controller.select") as mock_select:
            mock_select.select.return_value = ([fake_sock], [], [])
            result = ctrl.get_mute("/ch/1")

        assert result is True

    def test_toggle_mute(self, ctrl, fake_sock):
        # First, get_mute returns False (unmuted)
        resp = OscMessage("/ch/1/mute").add_int(0)
        fake_sock.enqueue_response(resp.encode())

        with patch("vault.wing.controller.select") as mock_select:
            mock_select.select.return_value = ([fake_sock], [], [])
            result = ctrl.toggle_mute("/ch/1")

        assert result is True  # Toggled to muted
        # Should have sent query + set_mute
        assert len(fake_sock.sent) == 2


class TestNaming:
    def test_set_name(self, ctrl, fake_sock):
        ctrl.set_name("/ch/1", "Vocals")
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/ch/1/name"
        assert msg.args[0] == ("s", "Vocals")

    def test_set_source_name(self, ctrl, fake_sock):
        ctrl.set_name("/src/1", "SM58")
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/src/1/name"


class TestHeadamp:
    def test_set_source_gain(self, ctrl, fake_sock):
        ctrl.set_source_gain(1, 24.0)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/src/1/ha/gain"
        assert msg.args[0] == ("s", "24.0")

    def test_set_phantom(self, ctrl, fake_sock):
        ctrl.set_phantom(1, True)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/src/1/ha/phantom"
        assert msg.args[0] == ("i", 1)


class TestEQ:
    def test_set_eq_on(self, ctrl, fake_sock):
        ctrl.set_eq_on("/ch/1", True)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/ch/1/eq/on"
        assert msg.args[0] == ("i", 1)

    def test_set_eq_band_freq(self, ctrl, fake_sock):
        ctrl.set_eq_band("/ch/1", 3, freq=1000.0)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/ch/1/eq/3/f"
        assert abs(msg.args[0][1] - 1000.0) < 1e-3

    def test_set_eq_band_multiple(self, ctrl, fake_sock):
        ctrl.set_eq_band("/ch/1", 2, freq=500.0, gain=3.0, q=1.5)
        assert len(fake_sock.sent) == 3  # freq, gain, q

    def test_set_lowcut(self, ctrl, fake_sock):
        ctrl.set_lowcut("/ch/1", 80.0)
        assert len(fake_sock.sent) == 2  # on + freq
        on_msg = OscMessage.decode(fake_sock.sent[0][0])
        assert on_msg.address == "/ch/1/eq/lc/on"
        freq_msg = OscMessage.decode(fake_sock.sent[1][0])
        assert freq_msg.address == "/ch/1/eq/lc/f"

    def test_set_highcut(self, ctrl, fake_sock):
        ctrl.set_highcut("/ch/1", 12000.0)
        assert len(fake_sock.sent) == 2


class TestBusSends:
    def test_set_send_level(self, ctrl, fake_sock):
        ctrl.set_send_level(1, 3, 0.6)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/ch/1/send/3/lvl"
        assert abs(msg.args[0][1] - 0.6) < 1e-6

    def test_set_send_on(self, ctrl, fake_sock):
        ctrl.set_send_on(1, 3, True)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/ch/1/send/3/on"
        assert msg.args[0] == ("i", 1)

    def test_set_send_pan(self, ctrl, fake_sock):
        ctrl.set_send_pan(1, 3, -0.5)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/ch/1/send/3/pan"


class TestDCA:
    def test_set_dca_fader(self, ctrl, fake_sock):
        ctrl.set_dca_fader(1, 0.8)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/dca/1/fdr"

    def test_set_dca_mute(self, ctrl, fake_sock):
        ctrl.set_dca_mute(2, True)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/dca/2/mute"


class TestEffects:
    def test_set_fx_param_float(self, ctrl, fake_sock):
        ctrl.set_fx_param(1, "time", 500.0)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/fx/1/time"
        assert msg.args[0][0] == "f"

    def test_set_fx_param_int(self, ctrl, fake_sock):
        ctrl.set_fx_param(1, "mode", 2)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.args[0][0] == "i"

    def test_set_fx_param_string(self, ctrl, fake_sock):
        ctrl.set_fx_param(1, "name", "Delay")
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.args[0] == ("s", "Delay")


class TestScenes:
    def test_load_scene(self, ctrl, fake_sock):
        ctrl.load_scene(5)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/-snap/load"
        assert msg.args[0] == ("i", 5)

    def test_save_scene(self, ctrl, fake_sock):
        ctrl.save_scene(3)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/-snap/save"
        assert msg.args[0] == ("i", 3)


class TestDynamics:
    def test_gate_on(self, ctrl, fake_sock):
        ctrl.set_gate_on("/ch/1", True)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/ch/1/gate/on"

    def test_comp_on(self, ctrl, fake_sock):
        ctrl.set_comp_on("/ch/1", True)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/ch/1/dyn/on"

    def test_comp_threshold(self, ctrl, fake_sock):
        ctrl.set_comp_threshold("/ch/1", -20.0)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/ch/1/dyn/thr"

    def test_comp_ratio(self, ctrl, fake_sock):
        ctrl.set_comp_ratio("/ch/1", 4.0)
        msg = OscMessage.decode(fake_sock.sent[0][0])
        assert msg.address == "/ch/1/dyn/ratio"


class TestBulkOperations:
    def test_mute_all_default(self, ctrl, fake_sock):
        ctrl.mute_all_channels()
        assert len(fake_sock.sent) == 40

    def test_mute_specific(self, ctrl, fake_sock):
        ctrl.mute_all_channels([1, 2, 3])
        assert len(fake_sock.sent) == 3

    def test_unmute_all(self, ctrl, fake_sock):
        ctrl.unmute_all_channels(range(1, 5))
        assert len(fake_sock.sent) == 4
        for data, _ in fake_sock.sent:
            msg = OscMessage.decode(data)
            assert msg.args[0] == ("i", 0)


class TestStateCache:
    def test_state_populated_by_set(self, ctrl, fake_sock):
        ctrl.set_fader("/ch/1", 0.5)
        ctrl.set_mute("/ch/2", True)
        ctrl.set_name("/ch/3", "Guitar")

        state = ctrl.state
        assert state["/ch/1/fdr"] == 0.5
        assert state["/ch/2/mute"] == 1
        assert state["/ch/3/name"] == "Guitar"

    def test_state_is_copy(self, ctrl, fake_sock):
        ctrl.set_fader("/ch/1", 0.5)
        state = ctrl.state
        state["/ch/1/fdr"] = 999  # Modify copy
        assert ctrl.state["/ch/1/fdr"] == 0.5  # Original unchanged


class TestRepr:
    def test_connected(self, ctrl):
        assert "connected" in repr(ctrl)
        assert "192.168.1.100" in repr(ctrl)

    def test_disconnected(self):
        ctrl = WingController(ip="10.0.0.1")
        assert "disconnected" in repr(ctrl)
