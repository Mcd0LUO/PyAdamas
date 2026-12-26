"""Binary/text conversions, small subset.

Covers hexlify / unhexlify / b2a_hex / a2b_hex (including sep= and
bytes_per_sep=), a2b_base64 / b2a_base64, crc32 / crc_hqx and Error. As in
CPython, hexlify/a2b_hex accept bytes or an ASCII str, and a non-hexadecimal
character raises Error (a ValueError subclass). a2b_base64 implements CPython
3.14's loose and strict modes (strict_mode=) with byte-identical error messages.
crc32/crc_hqx use pure Python lookup tables and need no native dependency.
"""


class Error(ValueError):
    pass


_HEX = "0123456789abcdef"
_B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
_VAL: list[int] = []
_i = 0
while _i < 256:
    _VAL.append(-1)
    _i += 1
_i = 0
while _i < 10:
    _VAL[48 + _i] = _i
    _i += 1
_i = 0
while _i < 6:
    _VAL[97 + _i] = 10 + _i
    _VAL[65 + _i] = 10 + _i
    _i += 1

# base64 alphabet lookup: table_a2b_base64 maps invalid characters to 64 (>= 64 means invalid).
_B64VAL: list[int] = []
_i = 0
while _i < 256:
    _B64VAL.append(-1)
    _i += 1
_i = 0
while _i < 26:
    _B64VAL[65 + _i] = _i
    _B64VAL[97 + _i] = 26 + _i
    _i += 1
_i = 0
while _i < 10:
    _B64VAL[48 + _i] = 52 + _i
    _i += 1
_B64VAL[43] = 62
_B64VAL[47] = 63


def _to_bytes(data: unknown) -> bytes:
    """Encode a str as ASCII bytes; anything else is returned unchanged (bytes path)."""
    if isinstance(data, str):
        s: str = data
        i: int = 0
        n: int = len(s)
        while i < n:
            if ord(s[i]) > 127:
                raise ValueError(
                    "string argument should contain only ASCII characters")
            i += 1
        return s.encode("ascii")
    return data


def _bytes_arg(data: unknown) -> bytes:
    """Require a bytes-like argument (CPython's hexlify/b2a_base64/crc reject str)."""
    if isinstance(data, str):
        raise TypeError("a bytes-like object is required, not 'str'")
    return data


def _sep_byte(sep: object) -> int:
    if isinstance(sep, str):
        s: str = sep
        if len(s) != 1:
            raise ValueError("sep must be length 1.")
        o: int = ord(s[0])
        if o > 127:
            raise ValueError("sep must be length 1.")
        return o
    b: bytes = sep
    if len(b) != 1:
        raise ValueError("sep must be length 1.")
    return b[0]


def hexlify(data: unknown, sep: object = None,
            bytes_per_sep: int = 1) -> bytes:
    d: bytes = _bytes_arg(data)
    n: int = len(d)
    if sep is None:
        out: list[int] = []
        for b in d:
            out.append(ord(_HEX[(b >> 4) & 15]))
            out.append(ord(_HEX[b & 15]))
        return bytes(out)
    sb: int = _sep_byte(sep)
    # CPython rule: bytes_per_sep > 0 groups from the right, < 0 groups from the
    # left, and 0 behaves like 1. A sep byte goes between groups.
    per: int = bytes_per_sep
    if per == 0:
        per = 1
    right: bool = per > 0
    if per < 0:
        per = -per
    out2: list[int] = []
    i = 0
    while i < n:
        if right:
            # Grouping per bytes from the right: whether a sep is needed between
            # the current byte and the left boundary depends on whether the bytes
            # remaining to the right are a multiple of per.
            if i > 0 and (n - i) % per == 0:
                out2.append(sb)
        else:
            if i > 0 and i % per == 0:
                out2.append(sb)
        b = d[i]
        out2.append(ord(_HEX[(b >> 4) & 15]))
        out2.append(ord(_HEX[b & 15]))
        i += 1
    return bytes(out2)


def unhexlify(data: unknown) -> bytes:
    d: bytes = _to_bytes(data)
    out: list[int] = []
    n = len(d)
    if n % 2 != 0:
        raise Error("Odd-length string")
    i = 0
    while i + 1 < n:
        hi = _VAL[d[i]]
        lo = _VAL[d[i + 1]]
        if hi < 0 or lo < 0:
            raise Error("Non-hexadecimal digit found")
        out.append((hi << 4) | lo)
        i += 2
    return bytes(out)


def b2a_hex(data: unknown, sep: object = None,
            bytes_per_sep: int = 1) -> bytes:
    return hexlify(data, sep, bytes_per_sep)


def a2b_hex(data: unknown) -> bytes:
    return unhexlify(data)


def _b64_encode_bytes(d: bytes) -> bytes:
    out: list[int] = []
    buf: int = 0
    bits: int = 0
    for b in d:
        buf = (buf << 8) | b
        bits += 8
        while bits >= 6:
            bits -= 6
            out.append(ord(_B64[(buf >> bits) & 63]))
    if bits > 0:
        out.append(ord(_B64[(buf << (6 - bits)) & 63]))
    while len(out) % 4 != 0:
        out.append(61)
    return bytes(out)


def b2a_base64(data: unknown, newline: bool = True) -> bytes:
    d: bytes = _bytes_arg(data)
    enc = _b64_encode_bytes(d)
    if newline:
        return enc + b"\n"
    return enc


def a2b_base64(data: unknown, strict_mode: bool = False) -> bytes:
    """Decode following CPython binascii.a2b_base64, including 3.14's strict_mode."""
    d: bytes = _to_bytes(data)
    n: int = len(d)
    out: list[int] = []
    quad_pos: int = 0
    leftchar: int = 0
    pads: int = 0
    i: int = 0
    while i < n:
        ch: int = d[i]
        if ch == 61:
            pads += 1
            if quad_pos >= 2 and quad_pos + pads <= 4:
                i += 1
                continue
            if not strict_mode:
                i += 1
                continue
            if quad_pos == 1:
                break
            if quad_pos == 0 and i == 0:
                raise Error("Leading padding not allowed")
            raise Error("Excess padding not allowed")
        v: int = 64
        if ch >= 0 and ch < 256:
            v = _B64VAL[ch]
        if v < 0:
            if strict_mode:
                raise Error("Only base64 data is allowed")
            i += 1
            continue
        if pads > 0 and strict_mode:
            if quad_pos + pads == 4:
                raise Error("Excess data after padding")
            raise Error("Discontinuous padding not allowed")
        pads = 0
        if quad_pos == 0:
            quad_pos = 1
            leftchar = v
        elif quad_pos == 1:
            quad_pos = 2
            out.append((leftchar << 2) | (v >> 4))
            leftchar = v & 15
        elif quad_pos == 2:
            quad_pos = 3
            out.append((leftchar << 4) | (v >> 2))
            leftchar = v & 3
        else:
            quad_pos = 0
            out.append((leftchar << 6) | v)
            leftchar = 0
        i += 1
    if quad_pos == 1:
        raise Error(
            "Invalid base64-encoded string: number of data characters (" +
            str((len(out) // 3) * 4 + 1) +
            ") cannot be 1 more than a multiple of 4")
    if quad_pos != 0 and quad_pos + pads < 4:
        raise Error("Incorrect padding")
    return bytes(out)


# ---- CRC ----

_CRC32_TAB: list[int] = []
_c = 0
while _c < 256:
    _v = _c
    _k = 0
    while _k < 8:
        if _v & 1:
            _v = 0xEDB88320 ^ (_v >> 1)
        else:
            _v = _v >> 1
        _k += 1
    _CRC32_TAB.append(_v)
    _c += 1

_CRC_HQX_TAB: list[int] = []
_c = 0
while _c < 256:
    _v = _c << 8
    _k = 0
    while _k < 8:
        if _v & 0x8000:
            _v = ((_v << 1) ^ 0x1021) & 0xFFFF
        else:
            _v = (_v << 1) & 0xFFFF
        _k += 1
    _CRC_HQX_TAB.append(_v)
    _c += 1


def crc32(data: unknown, value: int = 0) -> int:
    d: bytes = _bytes_arg(data)
    crc: int = (value & 0xFFFFFFFF) ^ 0xFFFFFFFF
    for b in d:
        crc = _CRC32_TAB[(crc ^ b) & 255] ^ (crc >> 8)
    return (crc ^ 0xFFFFFFFF) & 0xFFFFFFFF


def crc_hqx(data: unknown, crc: int) -> int:
    d: bytes = _bytes_arg(data)
    v: int = crc & 0xFFFF
    for b in d:
        v = ((v << 8) & 0xFF00) ^ _CRC_HQX_TAB[((v >> 8) ^ b) & 255]
    return v & 0xFFFF
