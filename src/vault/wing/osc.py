"""Pure-Python OSC (Open Sound Control) encoder/decoder.

Implements the OSC 1.0 message format used by the Behringer Wing for
remote control over UDP. Supports int32, float32, string, and blob types.

No external dependencies -- uses only Python's struct module.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field


def _pad4(length: int) -> int:
    """Round up to the next multiple of 4."""
    return (length + 3) & ~3


def _encode_string(s: str) -> bytes:
    """Encode an OSC string: null-terminated, padded to 4-byte boundary."""
    raw = s.encode("utf-8") + b"\x00"
    padded_len = _pad4(len(raw))
    return raw.ljust(padded_len, b"\x00")


def _decode_string(data: bytes, offset: int) -> tuple[str, int]:
    """Decode an OSC string starting at offset. Returns (string, new_offset)."""
    end = data.index(b"\x00", offset)
    s = data[offset:end].decode("utf-8")
    new_offset = _pad4(end + 1)
    return s, new_offset


def _encode_int32(value: int) -> bytes:
    """Encode a 32-bit big-endian integer."""
    return struct.pack(">i", value)


def _encode_float32(value: float) -> bytes:
    """Encode a 32-bit big-endian float."""
    return struct.pack(">f", value)


def _encode_blob(data: bytes) -> bytes:
    """Encode an OSC blob: 4-byte length prefix + data padded to 4 bytes."""
    length = len(data)
    padded_len = _pad4(length)
    return struct.pack(">i", length) + data.ljust(padded_len, b"\x00")


@dataclass
class OscMessage:
    """An OSC message with an address pattern and typed arguments.

    Attributes:
        address: OSC address pattern (e.g., "/ch/1/fdr").
        args: List of (typetag, value) tuples. Supported typetags:
              'i' = int32, 'f' = float32, 's' = string, 'b' = blob.
    """

    address: str
    args: list[tuple[str, int | float | str | bytes]] = field(default_factory=list)

    def add_int(self, value: int) -> OscMessage:
        """Add a 32-bit integer argument."""
        self.args.append(("i", value))
        return self

    def add_float(self, value: float) -> OscMessage:
        """Add a 32-bit float argument."""
        self.args.append(("f", value))
        return self

    def add_string(self, value: str) -> OscMessage:
        """Add a string argument."""
        self.args.append(("s", value))
        return self

    def add_blob(self, value: bytes) -> OscMessage:
        """Add a blob argument."""
        self.args.append(("b", value))
        return self

    def encode(self) -> bytes:
        """Serialize this message to OSC wire format."""
        result = _encode_string(self.address)

        # Type tag string: comma + type characters
        typetag = "," + "".join(t for t, _ in self.args)
        result += _encode_string(typetag)

        # Argument data
        for tag, value in self.args:
            if tag == "i":
                result += _encode_int32(int(value))
            elif tag == "f":
                result += _encode_float32(float(value))
            elif tag == "s":
                result += _encode_string(str(value))
            elif tag == "b":
                result += _encode_blob(bytes(value))
            else:
                raise ValueError(f"Unknown OSC type tag: {tag!r}")

        return result

    @classmethod
    def decode(cls, data: bytes) -> OscMessage:
        """Deserialize an OSC message from wire format."""
        if len(data) < 4:
            raise ValueError("OSC message too short")

        # Decode address
        address, offset = _decode_string(data, 0)

        # Decode type tag string
        if offset >= len(data) or data[offset : offset + 1] != b",":
            # No arguments
            return cls(address=address)

        typetag_str, offset = _decode_string(data, offset)
        typetags = typetag_str[1:]  # Strip leading comma

        # Decode arguments
        args: list[tuple[str, int | float | str | bytes]] = []
        for tag in typetags:
            if tag == "i":
                value = struct.unpack_from(">i", data, offset)[0]
                offset += 4
                args.append(("i", value))
            elif tag == "f":
                value = struct.unpack_from(">f", data, offset)[0]
                offset += 4
                args.append(("f", value))
            elif tag == "s":
                value, offset = _decode_string(data, offset)
                args.append(("s", value))
            elif tag == "b":
                blob_len = struct.unpack_from(">i", data, offset)[0]
                offset += 4
                blob_data = data[offset : offset + blob_len]
                offset += _pad4(blob_len)
                args.append(("b", blob_data))
            else:
                raise ValueError(f"Unsupported OSC type tag: {tag!r}")

        return cls(address=address, args=args)

    def get_value(self, index: int = 0) -> int | float | str | bytes | None:
        """Get the value of an argument by index, or None if missing."""
        if index < len(self.args):
            return self.args[index][1]
        return None
