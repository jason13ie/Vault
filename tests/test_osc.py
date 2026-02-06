"""Tests for the OSC encoder/decoder."""

import struct

import pytest

from vault.wing.osc import OscMessage, _decode_string, _encode_string, _pad4


class TestPad4:
    def test_already_aligned(self):
        assert _pad4(0) == 0
        assert _pad4(4) == 4
        assert _pad4(8) == 8

    def test_needs_padding(self):
        assert _pad4(1) == 4
        assert _pad4(2) == 4
        assert _pad4(3) == 4
        assert _pad4(5) == 8
        assert _pad4(6) == 8
        assert _pad4(7) == 8


class TestEncodeString:
    def test_short_string(self):
        result = _encode_string("hi")
        # "hi" + null = 3 bytes, padded to 4
        assert result == b"hi\x00\x00"
        assert len(result) % 4 == 0

    def test_aligned_string(self):
        result = _encode_string("abc")
        # "abc" + null = 4 bytes, already aligned
        assert result == b"abc\x00"

    def test_empty_string(self):
        result = _encode_string("")
        # "" + null = 1 byte, padded to 4
        assert result == b"\x00\x00\x00\x00"

    def test_osc_address(self):
        result = _encode_string("/ch/1/fdr")
        # "/ch/1/fdr" = 9 chars + null = 10, padded to 12
        assert result.startswith(b"/ch/1/fdr\x00")
        assert len(result) % 4 == 0


class TestDecodeString:
    def test_roundtrip(self):
        for s in ["", "hi", "abc", "/ch/1/fdr", "Hello, World!"]:
            encoded = _encode_string(s)
            decoded, offset = _decode_string(encoded, 0)
            assert decoded == s
            assert offset == len(encoded)

    def test_offset(self):
        prefix = b"\x00\x00\x00\x00"  # 4 padding bytes
        encoded = prefix + _encode_string("test")
        decoded, offset = _decode_string(encoded, 4)
        assert decoded == "test"


class TestOscMessageEncode:
    def test_no_args(self):
        msg = OscMessage("/ch/1/fdr")
        data = msg.encode()
        # Should have address + "," typetag
        assert b"/ch/1/fdr\x00" in data
        assert b",\x00" in data

    def test_single_float(self):
        msg = OscMessage("/ch/1/fdr").add_float(0.75)
        data = msg.encode()
        assert b"/ch/1/fdr\x00" in data
        assert b",f\x00" in data
        # Float value should be present
        assert struct.pack(">f", 0.75) in data

    def test_single_int(self):
        msg = OscMessage("/ch/1/mute").add_int(1)
        data = msg.encode()
        assert b"/ch/1/mute\x00" in data
        assert b",i\x00" in data
        assert struct.pack(">i", 1) in data

    def test_single_string(self):
        msg = OscMessage("/ch/1/name").add_string("Vocals")
        data = msg.encode()
        assert b"/ch/1/name\x00" in data
        assert b",s\x00" in data
        assert b"Vocals\x00" in data

    def test_multiple_args(self):
        msg = OscMessage("/test")
        msg.add_int(42)
        msg.add_float(3.14)
        msg.add_string("hello")
        data = msg.encode()
        assert b",ifs\x00" in data

    def test_blob(self):
        msg = OscMessage("/test").add_blob(b"\x01\x02\x03")
        data = msg.encode()
        assert b",b\x00" in data

    def test_method_chaining(self):
        msg = OscMessage("/test").add_int(1).add_float(2.0).add_string("3")
        assert len(msg.args) == 3


class TestOscMessageDecode:
    def test_roundtrip_no_args(self):
        original = OscMessage("/ch/1/fdr")
        decoded = OscMessage.decode(original.encode())
        assert decoded.address == "/ch/1/fdr"
        assert decoded.args == []

    def test_roundtrip_float(self):
        original = OscMessage("/ch/1/fdr").add_float(0.75)
        decoded = OscMessage.decode(original.encode())
        assert decoded.address == "/ch/1/fdr"
        assert len(decoded.args) == 1
        assert decoded.args[0][0] == "f"
        assert abs(decoded.args[0][1] - 0.75) < 1e-6

    def test_roundtrip_int(self):
        original = OscMessage("/ch/1/mute").add_int(1)
        decoded = OscMessage.decode(original.encode())
        assert decoded.address == "/ch/1/mute"
        assert decoded.args[0] == ("i", 1)

    def test_roundtrip_string(self):
        original = OscMessage("/ch/1/name").add_string("Vocals")
        decoded = OscMessage.decode(original.encode())
        assert decoded.address == "/ch/1/name"
        assert decoded.args[0] == ("s", "Vocals")

    def test_roundtrip_multiple_args(self):
        original = OscMessage("/test")
        original.add_int(42).add_float(3.14).add_string("hello")
        decoded = OscMessage.decode(original.encode())

        assert decoded.address == "/test"
        assert len(decoded.args) == 3
        assert decoded.args[0] == ("i", 42)
        assert decoded.args[1][0] == "f"
        assert abs(decoded.args[1][1] - 3.14) < 0.01
        assert decoded.args[2] == ("s", "hello")

    def test_roundtrip_blob(self):
        blob_data = b"\x01\x02\x03\x04\x05"
        original = OscMessage("/test").add_blob(blob_data)
        decoded = OscMessage.decode(original.encode())
        assert decoded.args[0] == ("b", blob_data)

    def test_too_short(self):
        with pytest.raises(ValueError, match="too short"):
            OscMessage.decode(b"\x00")

    def test_get_value(self):
        msg = OscMessage("/test").add_int(42).add_float(3.14)
        assert msg.get_value(0) == 42
        assert abs(msg.get_value(1) - 3.14) < 0.01
        assert msg.get_value(2) is None
        assert msg.get_value(99) is None


class TestOscEdgeCases:
    def test_zero_float(self):
        msg = OscMessage("/test").add_float(0.0)
        decoded = OscMessage.decode(msg.encode())
        assert decoded.args[0][1] == 0.0

    def test_negative_int(self):
        msg = OscMessage("/test").add_int(-1)
        decoded = OscMessage.decode(msg.encode())
        assert decoded.args[0] == ("i", -1)

    def test_long_address(self):
        addr = "/ch/1/eq/3/f"
        msg = OscMessage(addr).add_float(1000.0)
        decoded = OscMessage.decode(msg.encode())
        assert decoded.address == addr

    def test_unicode_string(self):
        msg = OscMessage("/test").add_string("Mic \u00b51")
        decoded = OscMessage.decode(msg.encode())
        assert decoded.args[0][1] == "Mic \u00b51"

    def test_empty_blob(self):
        msg = OscMessage("/test").add_blob(b"")
        decoded = OscMessage.decode(msg.encode())
        assert decoded.args[0] == ("b", b"")

    def test_unknown_type_tag_encode(self):
        msg = OscMessage("/test")
        msg.args.append(("x", 42))
        with pytest.raises(ValueError, match="Unknown OSC type tag"):
            msg.encode()
