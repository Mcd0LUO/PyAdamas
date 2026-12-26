"""Cryptographically secure random numbers and tokens.

Covers token_bytes / token_hex / token_urlsafe / randbelow / randbits / choice /
compare_digest.

Semantic boundaries:
- The random source is os.urandom (the /dev/urandom primitive from the C glue),
  the same source as CPython's SystemRandom, so the tokens are safe for real
  secrets; when os.urandom is unavailable the runtime raises instead of silently
  falling back to the builtin random module.
- nbytes defaults to 32 through a None sentinel (as in CPython); an explicit
  negative value raises ValueError("negative argument not allowed").
- randbits(k) yields k <= 64 bit values; k > 64 wraps at the int64 width.
- compare_digest distinguishes str from bytes like CPython (mixing them raises
  TypeError) and rejects non-ASCII str with TypeError.
"""

import base64
import os
from typing import cast

_HEX = "0123456789abcdef"

_DEFAULT_BYTES = 32
_UNSET = -999999999


def token_bytes(nbytes: int = -999999999) -> bytes:
    """Return nbytes random bytes (32 by default)."""
    n: int = _DEFAULT_BYTES
    if nbytes != _UNSET:
        n = nbytes
    if n < 0:
        raise ValueError("negative argument not allowed")
    return os.urandom(n)


def token_hex(nbytes: int = -999999999) -> str:
    """Return 2*nbytes hex characters (64 by default)."""
    data = token_bytes(nbytes)
    out: list[str] = []
    for b in data:
        out.append(_HEX[b >> 4])
        out.append(_HEX[b & 15])
    return "".join(out)


def token_urlsafe(nbytes: int = -999999999) -> str:
    """Return URL-safe base64 text with the = padding removed."""
    data = token_bytes(nbytes)
    text = base64.urlsafe_b64encode(data).decode("ascii")
    n = len(text)
    while n > 0:
        if text[n - 1] == "=":
            n -= 1
        else:
            break
    return text[:n]


def randbits(k: int) -> int:
    """Return an int of k random bits (non-negative for k <= 64)."""
    if k < 0:
        raise ValueError("number of bits must be non-negative")
    if k == 0:
        return 0
    nbytes = (k + 7) // 8
    raw = os.urandom(nbytes)
    value = 0
    i = 0
    rem = k % 8
    while i < nbytes:
        b = raw[i]
        if i == 0 and rem != 0:
            b = b & ((1 << rem) - 1)
        value = value * 256 + b
        i += 1
    return value


def randbelow(n: int) -> int:
    """Return a random int in [0, n), using rejection sampling to avoid modulo bias."""
    if n <= 0:
        raise ValueError("Upper bound must be positive.")
    k = n.bit_length()
    r = randbits(k)
    while r >= n:
        r = randbits(k)
    return r


def _choice_seq(seq: list[unknown]) -> unknown:
    s: list[unknown] = seq
    n = len(s)
    if n == 0:
        raise IndexError("Cannot choose from an empty sequence")
    return s[randbelow(n)]


def _choice_str(seq: str) -> str:
    n = len(seq)
    if n == 0:
        raise IndexError("Cannot choose from an empty sequence")
    return seq[randbelow(n)]


def choice(seq: unknown) -> unknown:
    """Return one element of a non-empty sequence (list/tuple/str/bytes) with equal probability."""
    if isinstance(seq, str):
        return _choice_str(cast(str, seq))
    return _choice_seq(seq)


def _ascii_bytes(s: str) -> bytes:
    out: list[int] = []
    for ch in s:
        c = ord(ch)
        if c > 127:
            raise TypeError("comparing strings with non-ASCII characters is not supported")
        out.append(c)
    return bytes(out)


def _cmp_bytes(left: bytes, right: bytes) -> bool:
    if len(left) != len(right):
        return False
    diff = 0
    i = 0
    while i < len(left):
        diff = diff | (left[i] ^ right[i])
        i += 1
    return diff == 0


def compare_digest(a: object, b: object) -> bool:
    """Compare two str/bytes values in constant time (different lengths return False).

    As in CPython, mixing str with bytes raises TypeError and a non-ASCII str
    raises TypeError.
    """
    if isinstance(a, str) and isinstance(b, str):
        return _cmp_bytes(_ascii_bytes(cast(str, a)), _ascii_bytes(cast(str, b)))
    if isinstance(a, bytes) and isinstance(b, bytes):
        return _cmp_bytes(cast(bytes, a), cast(bytes, b))
    raise TypeError("unsupported operand types(s) or combination of types")
