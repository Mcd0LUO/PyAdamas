"""Independent CPython reference checks for runtime-shard audit 19.

This script intentionally imports no PyAdamas module and performs no build.
It records host-CPython behavior only; matching PyAdamas source is established
separately by static reading.
"""

from __future__ import annotations

import ctypes
import json
import math
import random
import sys


def show(title: str, fn) -> None:
    print(f"## {title}")
    try:
        print(repr(fn()))
    except BaseException as exc:  # noqa: BLE001 - audit probe
        print(f"{type(exc).__name__}: {exc}")
    print()


def randrange_full_step_counts() -> list[tuple[int, int, int]]:
    min_i64 = -(1 << 63)
    max_i64 = (1 << 63) - 1
    mask = (1 << 64) - 1

    def as_i64(value: int) -> int:
        value &= mask
        return value - (1 << 64) if value >= (1 << 63) else value

    width = max_i64 - min_i64
    result = []
    for step in (1, 2, max_i64):
        cp_count = (width + step - 1) // step
        wrapped_width = as_i64(width)
        wrapped_numerator = as_i64(wrapped_width + step - 1)
        pa_count = wrapped_numerator // step
        result.append((step, cp_count, pa_count))
    return result


def libc_strtod(text: bytes) -> tuple[float, int]:
    libc = ctypes.CDLL("msvcrt.dll")
    libc.strtod.restype = ctypes.c_double
    libc.strtod.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_char_p)]
    end = ctypes.c_char_p()
    value = libc.strtod(text, ctypes.byref(end))
    return value, len(text) - (0 if end.value is None else len(end.value))


def main() -> None:
    print(f"python={sys.version}")

    show("int repeated/trailing underscore", lambda: int("1__2"))
    show("int trailing underscore", lambda: int("1_"))
    show("int prefix underscore after base", lambda: int("0x_1", 16))
    show("int whitespace after sign", lambda: int("+ 1"))
    show("int whitespace between digits", lambda: int("1 2"))
    show("int overflow 9223372036854775808", lambda: int("9223372036854775808"))
    show("int negative overflow", lambda: int("-9223372036854775809"))

    show("float underscore between digits", lambda: float("1_2.3"))
    show("float fraction underscore", lambda: float("1.2_3"))
    show("float repeated underscore", lambda: float("1__2"))
    show("float leading underscore", lambda: float("_1.0"))
    show("float dot underscore", lambda: float("1._0"))
    show("float exponent underscore", lambda: float("1e_2"))
    show("float nan parenthesized payload", lambda: float("nan(abc)"))
    show("float inf capitalization", lambda: float("INFINITY"))

    def utf8_eof() -> tuple[str, int, int, str]:
        raw = b"\xe2\x82"
        decoded = raw.decode("utf-8", errors="replace")
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            return decoded, exc.start, exc.end, str(exc)
        return decoded, -1, -1, "no error"

    show("utf-8 incomplete trailing sequence", utf8_eof)

    def utf8_invalid_continuation() -> tuple[int, int, str]:
        try:
            b"\xe2\x82\xff".decode("utf-8")
        except UnicodeDecodeError as exc:
            return exc.start, exc.end, str(exc)
        return -1, -1, "no error"

    show("utf-8 invalid continuation range", utf8_invalid_continuation)

    rng = random.Random(0)
    show("getrandbits(64) is legal and may be high-bit", lambda: rng.getrandbits(64).bit_length())
    width = (1 << 64)
    show("randint full signed range width bit_length", lambda: width.bit_length())
    show("randrange full signed range width", lambda: (1 << 64) - 1)
    show("randrange stepped counts (CPython, i64-wrap model)", randrange_full_step_counts)

    show("json bool object keys", lambda: json.dumps({True: 1, False: 0}))
    show("json int object keys", lambda: json.dumps({1: "a", 2: "b"}))
    show("json float object keys", lambda: json.dumps({1.5: "a"}))

    show("math inf formatting", lambda: f"{math.inf:.1f}")
    show("libc strtod nan payload consumed length", lambda: libc_strtod(b"nan(abc)"))
    show("libc strtod nan suffix consumed length", lambda: libc_strtod(b"nan(abc)tail"))


if __name__ == "__main__":
    main()
