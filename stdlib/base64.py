"""Base64, base32 and base16 codecs built on binascii.

Covers b64encode / b64decode / urlsafe_b64encode / urlsafe_b64decode /
standard_b64encode / standard_b64decode / b16encode / b16decode / b32encode /
b32decode / b32hexencode / b32hexdecode / encodebytes / decodebytes.

Aligned with CPython 3.14:
- input accepts bytes or an ASCII str (a non-ASCII str raises ValueError);
- b64encode/b64decode support altchars=, and b64decode supports validate= via
  binascii.a2b_base64(strict_mode=), with identical error messages;
- b16encode emits upper case, while b16decode accepts upper case only unless
  casefold= is given;
- b32decode supports casefold= and map01=, and b32hexencode/b32hexdecode use
  the RFC 4648 base32hex alphabet.
a85/b85/z85 are not modelled, and every decoder returns bytes.
"""

import binascii

_B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
_URL = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
_B32HEX = "0123456789ABCDEFGHIJKLMNOPQRSTUV"
_HEX = "0123456789abcdef"
_HEX_UP = "0123456789ABCDEF"

_b32_lookup: list[int] = []
_b32hex_lookup: list[int] = []
_i = 0
while _i < 256:
    _b32_lookup.append(-1)
    _b32hex_lookup.append(-1)
    _i += 1
_i = 0
while _i < 32:
    _b32_lookup[ord(_B32[_i])] = _i
    _b32hex_lookup[ord(_B32HEX[_i])] = _i
    _i += 1

_hex_lookup: list[int] = []
_i = 0
while _i < 256:
    _hex_lookup.append(-1)
    _i += 1
_i = 0
while _i < 10:
    _hex_lookup[48 + _i] = _i
    _i += 1
_i = 0
while _i < 6:
    _hex_lookup[97 + _i] = 10 + _i
    _hex_lookup[65 + _i] = 10 + _i
    _i += 1


def _to_bytes(data: unknown) -> bytes:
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
    if isinstance(data, str):
        raise TypeError("a bytes-like object is required, not 'str'")
    return data


def _altchars(altchars: object) -> bytes:
    a: bytes = _bytes_arg(altchars)
    if len(a) != 2:
        raise AssertionError("altchars must be length 2")
    return a


# b64 encoding goes through the C intrinsic (__pa_b64encode) and only substitutes
# bytes when altchars is given; decoding always goes through binascii.a2b_base64 so
# CPython's padding and strict-mode semantics are reproduced exactly.


def b64encode(data: unknown, altchars: object = None) -> bytes:
    d: bytes = _bytes_arg(data)
    enc: bytes = __pa_b64encode(d, 0)
    if altchars is None:
        return enc
    a = _altchars(altchars)
    a0: int = a[0]
    a1: int = a[1]
    out: list[int] = []
    for b in enc:
        if b == 43:
            out.append(a0)
        elif b == 47:
            out.append(a1)
        else:
            out.append(b)
    return bytes(out)


def urlsafe_b64encode(data: unknown) -> bytes:
    d: bytes = _bytes_arg(data)
    return __pa_b64encode(d, 1)


def b64decode(data: unknown, altchars: object = None,
              validate: bool = False) -> bytes:
    d: bytes = _to_bytes(data)
    if altchars is not None:
        a = _altchars(altchars)
        a0: int = a[0]
        a1: int = a[1]
        conv: list[int] = []
        for b in d:
            if b == a0:
                conv.append(43)
            elif b == a1:
                conv.append(47)
            else:
                conv.append(b)
        d = bytes(conv)
    return binascii.a2b_base64(d, strict_mode=validate)


def standard_b64encode(data: unknown) -> bytes:
    d: bytes = _bytes_arg(data)
    return __pa_b64encode(d, 0)


def standard_b64decode(data: unknown) -> bytes:
    return b64decode(data)


def b16encode(data: unknown) -> bytes:
    d: bytes = _bytes_arg(data)
    # CPython's b16encode emits upper-case hex (binascii.hexlify(s).upper()).
    out: list[int] = []
    for b in d:
        out.append(ord(_HEX_UP[(b >> 4) & 15]))
        out.append(ord(_HEX_UP[b & 15]))
    return bytes(out)


def b16decode(data: unknown, casefold: bool = False) -> bytes:
    # CPython's b16decode accepts only the upper-case alphabet by default
    # (casefold=True admits lower case). The character set is checked before the
    # length: an illegal character reports Non-base16 digit found, an odd length
    # reports Odd-length string.
    d: bytes = _to_bytes(data)
    n = len(d)
    i = 0
    while i < n:
        c = d[i]
        if c >= 97 and c <= 102:
            if not casefold:
                raise binascii.Error("Non-base16 digit found")
        elif _hex_lookup[c] < 0:
            raise binascii.Error("Non-base16 digit found")
        i += 1
    if n % 2 != 0:
        raise binascii.Error("Odd-length string")
    out: list[int] = []
    i = 0
    while i + 1 < n:
        hi = _hex_lookup[d[i]]
        lo = _hex_lookup[d[i + 1]]
        out.append((hi << 4) | lo)
        i += 2
    return bytes(out)


def _b32_encode_with(data: bytes, alphabet: str) -> bytes:
    out: list[int] = []
    buf = 0
    bits = 0
    for b in data:
        buf = (buf << 8) | b
        bits += 8
        while bits >= 5:
            bits -= 5
            out.append(ord(alphabet[(buf >> bits) & 31]))
    if bits > 0:
        out.append(ord(alphabet[(buf << (5 - bits)) & 31]))
    while len(out) % 8 != 0:
        out.append(61)
    return bytes(out)


def b32encode(data: unknown) -> bytes:
    return _b32_encode_with(_bytes_arg(data), _B32)


def b32hexencode(data: unknown) -> bytes:
    return _b32_encode_with(_bytes_arg(data), _B32HEX)


def _b32_decode_with(data: bytes, lookup: list[int], casefold: bool,
                     map01: object) -> bytes:
    d: bytes = data
    if map01 is not None:
        m: bytes = _to_bytes(map01)
        if len(m) != 1:
            raise AssertionError("map01 must be length 1")
        m1: int = m[0]
        conv: list[int] = []
        for b in d:
            if b == 48:
                conv.append(79)
            elif b == 49:
                conv.append(m1)
            else:
                conv.append(b)
        d = bytes(conv)
    if casefold:
        conv2: list[int] = []
        for b in d:
            if b >= 97 and b <= 122:
                conv2.append(b - 32)
            else:
                conv2.append(b)
        d = bytes(conv2)
    # CPython's rules: the length must be a multiple of 8; the number of trailing
    # '=' may be 0/1/3/4/6; the alphabet is upper case by default (casefold=True
    # admits lower case).
    n: int = len(d)
    if n % 8 != 0:
        raise binascii.Error("Incorrect padding")
    end = n
    while end > 0 and d[end - 1] == 61:
        end -= 1
    padchars = n - end
    out: list[int] = []
    buf = 0
    bits = 0
    i = 0
    while i < end:
        v = lookup[d[i]]
        if v < 0:
            raise binascii.Error("Non-base32 digit found")
        buf = (buf << 5) | v
        bits += 5
        if bits >= 8:
            bits -= 8
            out.append((buf >> bits) & 255)
            buf = buf & ((1 << bits) - 1)
        i += 1
    if padchars != 0 and padchars != 1 and padchars != 3 and padchars != 4 and padchars != 6:
        raise binascii.Error("Incorrect padding")
    if padchars != 0 and len(out) > 0:
        full = (end // 8) * 5
        leftover = (43 - 5 * padchars) // 8
        want = full + leftover
        if len(out) > want:
            out = out[:want]
    return bytes(out)


def b32decode(data: unknown, casefold: bool = False,
              map01: object = None) -> bytes:
    return _b32_decode_with(_to_bytes(data), _b32_lookup, casefold, map01)


def b32hexdecode(data: unknown, casefold: bool = False) -> bytes:
    return _b32_decode_with(_to_bytes(data), _b32hex_lookup, casefold, None)


def encodebytes(data: unknown) -> bytes:
    d: bytes = _bytes_arg(data)
    enc = b64encode(d)
    out: list[int] = []
    i = 0
    while i < len(enc):
        chunk = enc[i:i + 76]
        for ch in chunk:
            out.append(ch)
        out.append(10)
        i += 76
    return bytes(out)


def decodebytes(data: unknown) -> bytes:
    return b64decode(data)


def urlsafe_b64decode(data: unknown) -> bytes:
    return b64decode(data, b"-_")
