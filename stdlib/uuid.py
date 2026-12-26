"""RFC 4122 UUIDs: UUID / uuid1 / uuid3 / uuid4 / uuid5 / NAMESPACE_* / getnode.

- uuid4() builds an RFC 4122 version 4 UUID from os.urandom(16) and sets the
  version/variant bits;
- uuid1() builds a version 1 UUID from the 100ns time.time_ns timestamp plus a
  random clock_seq and a node (the cached random multicast node from getnode);
- uuid3/uuid5 hash the namespace UUID bytes plus the UTF-8 name with MD5/SHA-1 as
  in CPython;
- UUID() accepts a hex string (with hyphens, braces or the urn:uuid: prefix),
  bytes, bytes_le, fields, or a (64-bit) int, and exposes hex/bytes/bytes_le/
  fields/version/variant/urn/time/clock_seq/node.

Semantic boundary: pa integers are 64-bit and cannot hold CPython's 128-bit
UUID.int, so UUID(int=...) only accepts 64-bit values (the high half stays zero)
and there is no u.int attribute; uuid6/uuid7/uuid8 are not implemented.
"""

import os
import time

from typing import cast

_NAMESPACE_DNS_HEX = "6ba7b8109dad11d180b400c04fd430c8"
_NAMESPACE_URL_HEX = "6ba7b8119dad11d180b400c04fd430c8"
_NAMESPACE_OID_HEX = "6ba7b8129dad11d180b400c04fd430c8"
_NAMESPACE_X500_HEX = "6ba7b8149dad11d180b400c04fd430c8"

_HEX_DIGITS = "0123456789abcdef"
_M64 = 0xFFFFFFFFFFFFFFFF
_UNSET = "__pa_uuid_unset__"
_UNSET_BYTES = b"__pa_uuid_unset__"


def _hex_int(s: str) -> int:
    v = 0
    i = 0
    while i < len(s):
        c = s[i]
        d = _HEX_DIGITS.find(c)
        if d < 0:
            raise ValueError("non-hexadecimal number found in fromhex() arg")
        v = v * 16 + d
        i += 1
    return v


def _pad_hex(v: int, width: int) -> str:
    if v < 0:
        raise ValueError("negative value")
    s = "%x" % v
    while len(s) < width:
        s = "0" + s
    if len(s) > width:
        raise ValueError("value out of range")
    return s


def _bytes_to_hex(b: bytes) -> str:
    out: list[str] = []
    for v in b:
        out.append(_HEX_DIGITS[(v >> 4) & 15])
        out.append(_HEX_DIGITS[v & 15])
    return "".join(out)


def _hex_to_bytes(h: str) -> bytes:
    out: list[int] = []
    i = 0
    while i < len(h):
        hi = _HEX_DIGITS.find(h[i])
        lo = _HEX_DIGITS.find(h[i + 1])
        out.append((hi << 4) | lo)
        i += 2
    return bytes(out)


def _parse_hex_text(s: str) -> str:
    t = s.strip().lower()
    if t.startswith("urn:uuid:"):
        t = t[9:]
    if t.startswith("{") and t.endswith("}"):
        t = t[1:len(t) - 1]
    t = t.replace("-", "")
    if len(t) != 32:
        raise ValueError("badly formed hexadecimal UUID string")
    i = 0
    while i < 32:
        if _HEX_DIGITS.find(t[i]) < 0:
            raise ValueError("badly formed hexadecimal UUID string")
        i += 1
    return t


def _parse_bytes(b: bytes, little: bool) -> str:
    if len(b) != 16:
        raise ValueError("bytes is not a 16-char string")
    if not little:
        return _bytes_to_hex(b)
    # bytes_le: first 3 fields little-endian
    out: list[int] = [b[3], b[2], b[1], b[0], b[5], b[4], b[7], b[6]]
    i = 8
    while i < 16:
        out.append(b[i])
        i += 1
    return _bytes_to_hex(bytes(out))


def _parse_fields(v: tuple[int, ...]) -> str:
    a: tuple[int, ...] = v
    if len(a) != 6:
        raise ValueError("fields is not a 6-tuple")
    ranges: list[int] = [1 << 32, 1 << 16, 1 << 16, 256, 256, 1 << 48]
    i = 0
    while i < 6:
        av: int = a[i]
        if av < 0 or av >= ranges[i]:
            raise ValueError("field out of range")
        i += 1
    return (_pad_hex(a[0], 8) + _pad_hex(a[1], 4) + _pad_hex(a[2], 4)
            + _pad_hex(a[3], 2) + _pad_hex(a[4], 2) + _pad_hex(a[5], 12))


def _parse_int(iv: int) -> str:
    if iv < 0:
        raise ValueError("int is out of range (need a 128-bit unsigned value)")
    s = "%x" % iv
    if len(s) > 32:
        raise ValueError("int is out of range (need a 128-bit unsigned value)")
    while len(s) < 32:
        s = "0" + s
    return s


def _apply_version(h: str, version: int) -> str:
    if version == 0:
        return h
    if version < 0 or version > 15:
        raise ValueError("illegal version number")
    h2 = h[:12] + _HEX_DIGITS[version] + h[13:]
    vn = _HEX_DIGITS.find(h2[16])
    return h2[:16] + _HEX_DIGITS[(vn & 3) | 8] + h2[17:]


class UUID:
    hex: str

    def __init__(self, hex: str = "__pa_uuid_unset__", bytes: bytes = b"__pa_uuid_unset__",
                 bytes_le: bytes = b"__pa_uuid_unset__", fields: tuple[int, ...] = None,
                 int: int = -1, version: int = 0,
                 *, is_safe: bool = False) -> None:
        h = ""
        if hex != _UNSET:
            h = _parse_hex_text(hex)
        elif bytes != _UNSET_BYTES:
            h = _parse_bytes(bytes, False)
        elif bytes_le != _UNSET_BYTES:
            h = _parse_bytes(bytes_le, True)
        elif fields is not None:
            h = _parse_fields(fields)
        elif int != -1:
            h = _parse_int(int)
        else:
            raise TypeError("one of the hex, bytes, bytes_le, fields, or int arguments must be given")
        h = _apply_version(h, version)
        self.hex = h

    def __str__(self) -> str:
        h = self.hex
        return (h[0:8] + "-" + h[8:12] + "-" + h[12:16] + "-" + h[16:20]
                + "-" + h[20:32])

    def __repr__(self) -> str:
        return "UUID('" + str(self) + "')"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, UUID):
            return False
        other_uuid: UUID = cast(object, other)
        return self.hex == other_uuid.hex

    def __hash__(self) -> int:
        return hash(self.hex)

    @property
    def bytes(self) -> bytes:
        return _hex_to_bytes(self.hex)

    @property
    def bytes_le(self) -> bytes:
        b = _hex_to_bytes(self.hex)
        out: list[int] = [b[3], b[2], b[1], b[0], b[5], b[4], b[7], b[6]]
        i = 8
        while i < 16:
            out.append(b[i])
            i += 1
        return bytes(out)

    @property
    def fields(self) -> tuple[int, int, int, int, int, int]:
        h = self.hex
        return (_hex_int(h[0:8]), _hex_int(h[8:12]), _hex_int(h[12:16]),
                _hex_int(h[16:18]), _hex_int(h[18:20]), _hex_int(h[20:32]))

    @property
    def time_low(self) -> int:
        return _hex_int(self.hex[0:8])

    @property
    def time_mid(self) -> int:
        return _hex_int(self.hex[8:12])

    @property
    def time_hi_version(self) -> int:
        return _hex_int(self.hex[12:16])

    @property
    def clock_seq_hi_variant(self) -> int:
        return _hex_int(self.hex[16:18])

    @property
    def clock_seq_low(self) -> int:
        return _hex_int(self.hex[18:20])

    @property
    def node(self) -> int:
        return _hex_int(self.hex[20:32])

    @property
    def time(self) -> int:
        return ((self.time_hi_version & 0x0FFF) << 48) | (self.time_mid << 32) | self.time_low

    @property
    def clock_seq(self) -> int:
        return ((self.clock_seq_hi_variant & 0x3F) << 8) | self.clock_seq_low

    @property
    def version(self) -> object:
        var = self.variant
        if var == "specified in RFC 4122":
            return _hex_int(self.hex[12])
        return None

    @property
    def variant(self) -> str:
        v = _hex_int(self.hex[16])
        if (v & 0x8) == 0:
            return "reserved for NCS compatibility"
        if (v & 0xC) == 0x8:
            return "specified in RFC 4122"
        if (v & 0xE) == 0xC:
            return "reserved for Microsoft compatibility"
        return "reserved for future definition"

    @property
    def urn(self) -> str:
        return "urn:uuid:" + str(self)


NAMESPACE_DNS: UUID = UUID(_NAMESPACE_DNS_HEX)
NAMESPACE_URL: UUID = UUID(_NAMESPACE_URL_HEX)
NAMESPACE_OID: UUID = UUID(_NAMESPACE_OID_HEX)
NAMESPACE_X500: UUID = UUID(_NAMESPACE_X500_HEX)


_node: int = -1


def getnode() -> int:
    """Return the 48-bit node id; with no NIC-reading primitive, use a cached random multicast node."""
    global _node
    if _node < 0:
        raw = os.urandom(6)
        v = 0
        for b in raw:
            v = (v * 256 + b) & _M64
        _node = v | 0x010000000000
    return _node


def uuid1(node: object = None, clock_seq: object = None) -> UUID:
    ns = time.time_ns()
    timestamp = ns // 100 + 0x01B21DD213814000
    if clock_seq is None:
        cb = os.urandom(2)
        seq = ((cb[0] << 8) | cb[1]) & 0x3FFF
    else:
        seq0: int = cast(int, clock_seq)
        seq = seq0 & 0x3FFF
    if node is None:
        nd: int = getnode()
    else:
        nd0: int = cast(int, node)
        nd = nd0 & 0xFFFFFFFFFFFF
    time_low = timestamp & 0xFFFFFFFF
    time_mid = (timestamp >> 32) & 0xFFFF
    time_hi = (timestamp >> 48) & 0x0FFF
    return UUID(fields=(time_low, time_mid, time_hi, 0x80 | ((seq >> 8) & 0x3F), seq & 0xFF, nd), version=1)


def uuid3(namespace: UUID, name: str) -> UUID:
    ns: UUID = namespace
    h = __import_md5(ns.bytes + name.encode("utf-8"))
    return UUID(bytes=h, version=3)


def uuid4() -> UUID:
    return UUID(bytes=os.urandom(16), version=4)


def uuid5(namespace: UUID, name: str) -> UUID:
    ns: UUID = namespace
    h = __import_sha1(ns.bytes + name.encode("utf-8"))
    return UUID(bytes=h[:16], version=5)


def __import_md5(data: bytes) -> bytes:
    import hashlib
    return hashlib.md5(data).digest()


def __import_sha1(data: bytes) -> bytes:
    import hashlib
    return hashlib.sha1(data).digest()
