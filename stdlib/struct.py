"""Binary packing and unpacking.

Implements pack, unpack, unpack_from, calcsize, iter_unpack, Struct and error,
with the byte-order prefixes < > ! = @ and the type codes x ? b B h H i I l L
q Q f d c s p, including repeat counts such as 4s or 2i.

Known limits of the pyadamas representation:
- There is no pack_into: pa bytes are immutable and there is no writable buffer
  primitive (use pack and concatenate the pieces).
- Integers are int64: unpacking a Q/L value whose high bit is set wraps to a
  negative number (CPython is arbitrary precision). pack applies CPython's
  range checks per type width, but an 8-byte unsigned value cannot exceed
  int64, so for it only non-negativity is checked.
- < > ! = use the standard sizes (l = 4); only @ uses native sizes (l = 8 on
  x86_64) and aligns each member to its own size, as CPython's native mode
  does.
- 's' and 'p' accept bytes or str: bytes and str share a runtime
  representation in pa and cannot be told apart on an unknown argument, so
  bytes are packed as "code point -> UTF-8" (identical for ASCII; encode
  non-UTF-8 byte strings before packing). Unpacked 's'/'p' values are tagged
  as bytes but print as str.
- unpack and unpack_from return tuples, while iter_unpack returns a list where
  CPython returns an iterator (documented difference).
"""


import math


class error(Exception):
    """Error raised by struct (bad format string, mismatched arguments)."""


_NATIVE_SIZES = {
    "?": 1, "b": 1, "B": 1, "h": 2, "H": 2, "i": 4, "I": 4,
    "l": 8, "L": 8, "q": 8, "Q": 8, "f": 4, "d": 8,
}
_STD_SIZES = {
    "?": 1, "b": 1, "B": 1, "h": 2, "H": 2, "i": 4, "I": 4,
    "l": 4, "L": 4, "q": 8, "Q": 8, "f": 4, "d": 8,
}
_INT_CODES = "bBhHiIlLqQ"
_SIGNED_CODES = "bhilq"


class _Layout:
    big: bool
    native: bool
    align: bool
    codes: list[str]
    counts: list[int]
    offsets: list[int]
    size: int

    def __init__(self) -> None:
        self.big = False
        self.native = False
        self.align = False
        self.codes = []
        self.counts = []
        self.offsets = []
        self.size = 0


def _item_size(code: str, native: bool) -> int:
    if code in ("s", "p", "c", "x", "?"):
        return 1
    if native:
        if code in _NATIVE_SIZES:
            return _NATIVE_SIZES[code]
    else:
        if code in _STD_SIZES:
            return _STD_SIZES[code]
    raise error("bad char in struct format")


def _parse(fmt: str) -> _Layout:
    lay = _Layout()
    i = 0
    have_prefix: bool = False
    while i < len(fmt):
        ch = fmt[i]
        if ch == " " or ch == "\t" or ch == "\n":
            i += 1
            continue
        if ch == "<" or ch == ">" or ch == "!" or ch == "=" or ch == "@":
            if have_prefix or len(lay.codes) > 0 or len(lay.counts) > 0:
                raise error("bad char in struct format")
            have_prefix = True
            if ch == "<":
                lay.big = False
                lay.native = False
                lay.align = False
            elif ch == ">" or ch == "!":
                lay.big = True
                lay.native = False
                lay.align = False
            elif ch == "=":
                # '=' is native byte order, standard sizes; only '@' is native
                lay.native = False
                lay.align = False
                lay.big = False
            else:
                lay.native = True
                lay.align = True
                lay.big = False
            i += 1
            continue
        n = 0
        digits = 0
        while i < len(fmt) and fmt[i].isdigit():
            n = n * 10 + int(fmt[i])
            i += 1
            digits += 1
        if digits == 0:
            n = 1
        if i >= len(fmt):
            raise error("bad format string")
        code = fmt[i]
        if code not in "xcbBhHiIlLqQfdcsp?":
            raise error("bad char in struct format")
        if code in "sp":
            if n > 1:
                pass
        offset = lay.size
        if lay.align:
            # CPython native mode aligns every field (including counted
            # arrays such as '@b2i') to the alignment of its base type.
            sz = _item_size(code, lay.native)
            if sz > 1:
                pad = (sz - (offset % sz)) % sz
                offset = offset + pad
        if code in ("s", "p", "c"):
            step = 1
        else:
            step = _item_size(code, lay.native)
        if code == "s" or code == "p":
            offset = lay.size
            step = 1
        lay.codes.append(code)
        lay.counts.append(n)
        lay.offsets.append(offset)
        lay.size = offset + step * n
        i += 1
    return lay


_LAYOUT_CACHE: dict[str, _Layout] = {}


def _parse_cached(fmt: str) -> _Layout:
    if fmt in _LAYOUT_CACHE:
        return _LAYOUT_CACHE[fmt]
    lay = _parse(fmt)
    if len(_LAYOUT_CACHE) < 256:
        _LAYOUT_CACHE[fmt] = lay
    return lay


def calcsize(fmt: str) -> int:
    """Return the size in bytes of the format string."""
    return _parse_cached(fmt).size


def _to_int(x: unknown) -> int:
    if isinstance(x, int):
        return x
    raise error("required argument is not an integer")


def _to_float(x: unknown) -> float:
    if isinstance(x, int) or isinstance(x, float):
        return float(x)
    raise error("required argument is not a float")


def _str_to_bytes(s: str) -> bytes:
    return s.encode()


def _bytes_id(b: bytes) -> bytes:
    return b


def _as_bytes(x: unknown) -> bytes:
    if isinstance(x, str):
        return _str_to_bytes(x)
    return _bytes_id(x)


# -- IEEE 754 bit-level codec (pure Python, no native helpers) ------


def _d_bits(x: float) -> tuple[int, int]:
    """Return the bit pattern of a double as (high 32 bits, low 32 bits)."""
    sign = 0
    if math.copysign(1.0, x) < 0.0:
        sign = 1
    v = x
    if sign == 1:
        v = -v
    if v == 0.0:
        return (sign << 31, 0)
    if math.isinf(v):
        return ((sign << 31) | 0x7FF00000, 0)
    if math.isnan(v):
        return ((sign << 31) | 0x7FF80000, 0)
    m, e = math.frexp(v)
    if e >= -1021:
        expf = e + 1022
        mant = int(m * 9007199254740992.0) - 4503599627370496
        hi = (sign << 31) | (expf << 20) | (mant >> 32)
        lo = mant & 4294967295
        return (hi, lo)
    # Subnormal: mant = round(v / 2**-1074)
    mant = int(math.ldexp(m, e + 1074))
    return (sign << 31, mant & 4294967295)


def _bits_d(hi: int, lo: int) -> float:
    """Decode a double from its high and low 32-bit words."""
    sign = -1.0 if (hi & 2147483648) != 0 else 1.0
    expf = (hi >> 20) & 2047
    mant = (hi & 1048575) * 4294967296 + lo
    if expf == 2047:
        if mant == 0:
            return sign * math.inf
        return math.nan
    if expf == 0:
        return sign * math.ldexp(mant, -1074)
    return sign * math.ldexp(mant + 4503599627370496, expf - 1075)


def _f_bits(x: float) -> int:
    """Return the 32-bit single-precision bit pattern of a float.

    The value is rounded to nearest.
    """
    sign = 0
    if math.copysign(1.0, x) < 0.0:
        sign = 1
    v = x
    if sign == 1:
        v = -v
    if v == 0.0:
        return sign << 31
    if math.isinf(v):
        return (sign << 31) | 0x7F800000
    if math.isnan(v):
        return (sign << 31) | 0x7FC00000
    m, e = math.frexp(v)
    if e > 128:
        return (sign << 31) | 0x7F800000
    if e >= -125:
        y = m * 16777216.0
        mant = int(y)
        if y - float(mant) >= 0.5:
            mant = mant + 1
        if mant >= 16777216:
            mant = mant // 2
            e = e + 1
        expf = e + 126
        if expf >= 255:
            return (sign << 31) | 0x7F800000
        return (sign << 31) | (expf << 23) | (mant - 8388608)
    # subnormal
    y = math.ldexp(m, e + 149)
    mant = int(y)
    if y - float(mant) >= 0.5:
        mant = mant + 1
    if mant >= 8388608:
        return (sign << 31) | (1 << 23) | 0
    return (sign << 31) | mant


def _bits_f(bits: int) -> float:
    sign = -1.0 if (bits & 2147483648) != 0 else 1.0
    expf = (bits >> 23) & 255
    mant = bits & 8388607
    if expf == 255:
        if mant == 0:
            return sign * math.inf
        return math.nan
    if expf == 0:
        return sign * math.ldexp(mant, -149)
    return sign * math.ldexp(mant + 8388608, expf - 150)


# -- byte assembly ------------------------------------------------------


def _bytes_of(v: int, n: int, big: bool) -> list[int]:
    out: list[int] = []
    i = 0
    if big:
        while i < n:
            shift = 8 * (n - 1 - i)
            out.append((v >> shift) & 255)
            i += 1
    else:
        while i < n:
            out.append((v >> (8 * i)) & 255)
            i += 1
    return out


def _read_uint(data: bytes, off: int, n: int, big: bool) -> int:
    v = 0
    i = 0
    if big:
        while i < n:
            v = (v << 8) | data[off + i]
            i += 1
    else:
        i = n - 1
        while i >= 0:
            v = (v << 8) | data[off + i]
            i -= 1
    return v


def _read_int(data: bytes, off: int, n: int, big: bool) -> int:
    v = _read_uint(data, off, n, big)
    if n == 8:
        return v
    if n == 1 and (v & 128) != 0:
        return v - 256
    if n == 2 and (v & 32768) != 0:
        return v - 65536
    if n == 4 and (v & 2147483648) != 0:
        return v - 4294967296
    return v


def _pad_to(buf: list[int], off: int) -> None:
    while len(buf) < off:
        buf.append(0)


# -- packing ------------------------------------------------------------


def _check_int_range(code: str, v: int, size: int) -> None:
    if code in _SIGNED_CODES:
        if size == 1:
            if v < -128 or v > 127:
                raise error("'b' format requires -128 <= number <= 127")
        elif size == 2:
            if v < -32768 or v > 32767:
                raise error("'h' format requires -32768 <= number <= 32767")
        elif size == 4:
            if v < -2147483648 or v > 2147483647:
                raise error("'" + code +
                            "' format requires -2147483648 <= number <= 2147483647")
        return
    if size == 1:
        if v < 0 or v > 255:
            raise error("'B' format requires 0 <= number <= 255")
    elif size == 2:
        if v < 0 or v > 65535:
            raise error("'H' format requires 0 <= number <= 65535")
    elif size == 4:
        if v < 0 or v > 4294967295:
            raise error("'" + code +
                        "' format requires 0 <= number <= 4294967295")
    else:
        if v < 0:
            raise error("'" + code +
                        "' format requires 0 <= number <= 18446744073709551615")


def _pack_with(lay: _Layout, args: tuple[unknown, ...]) -> bytes:
    needed: int = 0
    for k in range(len(lay.codes)):
        code0 = lay.codes[k]
        if code0 == "x":
            continue
        if code0 == "s" or code0 == "p":
            needed += 1
        else:
            needed += lay.counts[k]
    total: int = len(args)
    if needed != total:
        raise error("pack expected " + str(needed) + " items for packing (got "
                    + str(total) + ")")
    buf: list[int] = []
    argi = 0
    for k in range(len(lay.codes)):
        code = lay.codes[k]
        count = lay.counts[k]
        off = lay.offsets[k]
        _pad_to(buf, off)
        if code in "bBhHiIlLqQ":
            j = 0
            while j < count:
                v = _to_int(args[argi])
                argi += 1
                size = _item_size(code, lay.native)
                _check_int_range(code, v, size)
                buf.extend(_bytes_of(v, size, lay.big))
                j += 1
        elif code == "f":
            j = 0
            while j < count:
                bits = _f_bits(_to_float(args[argi]))
                argi += 1
                buf.extend(_bytes_of(bits, 4, lay.big))
                j += 1
        elif code == "d":
            j = 0
            while j < count:
                hi, lo = _d_bits(_to_float(args[argi]))
                argi += 1
                hi_b = _bytes_of(hi, 4, lay.big)
                lo_b = _bytes_of(lo, 4, lay.big)
                if lay.big:
                    buf.extend(hi_b)
                    buf.extend(lo_b)
                else:
                    buf.extend(lo_b)
                    buf.extend(hi_b)
                j += 1
        elif code == "?":
            j = 0
            while j < count:
                flag = args[argi]
                argi += 1
                if bool(flag):
                    buf.append(1)
                else:
                    buf.append(0)
                j += 1
        elif code == "c":
            j = 0
            while j < count:
                raw = _as_bytes(args[argi])
                argi += 1
                if len(raw) != 1:
                    raise error("char format requires a bytes object of length 1")
                buf.append(raw[0])
                j += 1
        elif code == "s":
            raw = _as_bytes(args[argi])
            argi += 1
            i = 0
            while i < count:
                if i < len(raw):
                    buf.append(raw[i])
                else:
                    buf.append(0)
                i += 1
        elif code == "p":
            raw = _as_bytes(args[argi])
            argi += 1
            limit = count - 1
            n = len(raw)
            if n > limit:
                n = limit
            buf.append(n)
            i = 0
            while i < limit:
                if i < n:
                    buf.append(raw[i])
                else:
                    buf.append(0)
                i += 1
        elif code == "x":
            i = 0
            while i < count:
                buf.append(0)
                i += 1
        _pad_to(buf, off + _item_size(code, lay.native) * count)
    _pad_to(buf, lay.size)
    return bytes(buf)


def pack(fmt: str, *args) -> bytes:
    """Pack the arguments into bytes according to the format string."""
    return _pack_with(_parse_cached(fmt), args)


# -- unpacking ----------------------------------------------------------


def _unpack_with(lay: _Layout, data: bytes, offset: int) -> tuple[unknown, ...]:
    if offset + lay.size > len(data):
        raise error("unpack requires a buffer of " + str(lay.size) + " bytes")
    vals: list[unknown] = []
    for k in range(len(lay.codes)):
        code = lay.codes[k]
        count = lay.counts[k]
        off = offset + lay.offsets[k]
        size = _item_size(code, lay.native)
        if code in "bBhHiIlLqQ":
            j = 0
            while j < count:
                p = off + j * size
                if code in _SIGNED_CODES:
                    vals.append(_read_int(data, p, size, lay.big))
                else:
                    vals.append(_read_uint(data, p, size, lay.big))
                j += 1
        elif code == "f":
            j = 0
            while j < count:
                p = off + j * 4
                bits = _read_uint(data, p, 4, lay.big)
                vals.append(_bits_f(bits))
                j += 1
        elif code == "d":
            j = 0
            while j < count:
                p = off + j * 8
                hi = _read_uint(data, p, 4, lay.big)
                lo = _read_uint(data, p + 4, 4, lay.big)
                if not lay.big:
                    hi = _read_uint(data, p + 4, 4, False)
                    lo = _read_uint(data, p, 4, False)
                vals.append(_bits_d(hi, lo))
                j += 1
        elif code == "?":
            j = 0
            while j < count:
                vals.append(data[off + j] != 0)
                j += 1
        elif code == "c":
            j = 0
            while j < count:
                vals.append(data[off + j:off + j + 1])
                j += 1
        elif code == "s":
            vals.append(data[off:off + count])
        elif code == "p":
            n = data[off]
            if n > count - 1:
                n = count - 1
            vals.append(data[off + 1:off + 1 + n])
        elif code == "x":
            pass
    return tuple(vals)


def _unpack_at(fmt: str, data: bytes, offset: int) -> tuple[unknown, ...]:
    return _unpack_with(_parse_cached(fmt), data, offset)


def unpack(fmt: str, data: bytes) -> tuple[unknown, ...]:
    """Unpack bytes according to the format string, returning a tuple."""
    return _unpack_with(_parse_cached(fmt), data, 0)


def _unpack_from_with(lay: _Layout, data: bytes, offset: int) -> tuple[unknown, ...]:
    if offset < 0 or offset + lay.size > len(data):
        raise error("unpack_from requires a buffer of at least "
                    + str(offset + lay.size) + " bytes for unpacking "
                    + str(lay.size) + " bytes at offset " + str(offset)
                    + " (actual buffer size is " + str(len(data)) + ")")
    return _unpack_with(lay, data, offset)


def unpack_from(fmt: str, data: bytes, offset: int = 0) -> tuple[unknown, ...]:
    """Unpack starting at offset."""
    return _unpack_from_with(_parse_cached(fmt), data, offset)


def _iter_unpack_with(lay: _Layout, data: bytes) -> list[tuple[unknown, ...]]:
    if lay.size <= 0:
        raise error("cannot iteratively unpack with a struct of length 0")
    out: list[tuple[unknown, ...]] = []
    if len(data) % lay.size != 0:
        raise error("iterative unpacking requires a buffer of a multiple of "
                    + str(lay.size) + " bytes")
    off = 0
    while off + lay.size <= len(data):
        out.append(_unpack_with(lay, data, off))
        off = off + lay.size
    return out


def iter_unpack(fmt: str, data: bytes) -> list[tuple[unknown, ...]]:
    """Unpack record by record, returning a list of tuples.

    CPython returns an iterator here instead.
    """
    return _iter_unpack_with(_parse_cached(fmt), data)


class Struct:
    """Precompiled format string (CPython's struct.Struct)."""

    format: str
    size: int
    _layout: _Layout

    def __init__(self, format: str) -> None:
        self.format = format
        self._layout = _parse_cached(format)
        self.size = self._layout.size

    def pack(self, *args) -> bytes:
        return _pack_with(self._layout, args)

    def unpack(self, buffer: bytes) -> tuple[unknown, ...]:
        return _unpack_with(self._layout, buffer, 0)

    def unpack_from(self, buffer: bytes,
                    offset: int = 0) -> tuple[unknown, ...]:
        return _unpack_from_with(self._layout, buffer, offset)

    def iter_unpack(self, buffer: bytes) -> list[tuple[unknown, ...]]:
        return _iter_unpack_with(self._layout, buffer)

    def __repr__(self) -> str:
        return "Struct(" + repr(self.format) + ")"
