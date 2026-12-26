"""Thin codecs wrapper: encode / decode plus the common BOM byte constants.

encode(s, encoding="utf-8", errors="strict") and decode(b, ...) delegate to
str.encode / bytes.decode; errors is passed straight through to the underlying
encoder or decoder.

Differences from CPython:
- Encoding names are not normalized: common aliases work because str.encode
  supports them, but exotic aliases and custom codecs do not.
- No CodecInfo / register / lookup / open / IncrementalEncoder.
- bytes only covers the representation shared with CPython bytes; non-ASCII code
  points follow the PA str <-> bytes conversion rules (see
  docs/reference/compatibility.md).
- Runtime behavior for the errors values the encoder implements is whatever the
  underlying encode/decode does.
"""

# Build non-ASCII byte constants with bytes([...]) plus annotations: the module
# constant table can then carry a type, and byte literals above 0x7f are not
# inlined into caller sources (a frontend restriction).
BOM: bytes = bytes([255, 254])
BOM_UTF8: bytes = bytes([239, 187, 191])
BOM_UTF16: bytes = bytes([255, 254])
BOM_UTF16_LE: bytes = bytes([255, 254])
BOM_UTF16_BE: bytes = bytes([254, 255])
BOM_UTF32: bytes = bytes([255, 254, 0, 0])
BOM_UTF32_LE: bytes = bytes([255, 254, 0, 0])
BOM_UTF32_BE: bytes = bytes([0, 0, 254, 255])


def encode(s: str, encoding: str = "utf-8", errors: str = "strict") -> bytes:
    """Equivalent to CPython codecs.encode(s, encoding, errors)."""
    return s.encode(encoding, errors)


def decode(b: bytes, encoding: str = "utf-8", errors: str = "strict") -> str:
    """Equivalent to CPython codecs.decode(b, encoding, errors)."""
    return b.decode(encoding, errors)
