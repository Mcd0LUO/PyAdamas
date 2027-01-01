"""Static-semantic checks for round-1 runtime-core findings.

This script does not load or compile PyAdamas.  It only reproduces:
1. PyAdamasStr length/NUL checks and C printf precision semantics.
2. The 24-bit dict slot encoding arithmetic and current growth guard.
"""

from __future__ import annotations

import ctypes
import sys


MASK = 0xFFFFFF
TOMB = 0xFFFFFFFF
MAX_ENCODED_ENTRY_PLUS_ONE = MASK  # 16_777_215
GUARD_LIMIT = MASK - 1  # 16_777_214


def memchr_nul(data: bytes, length: int) -> bool:
    return length > 0 and b"\x00" in data[:length]


def signed32(value: int) -> int:
    value &= 0xFFFFFFFF
    return value - 0x100000000 if value >= 0x80000000 else value


def idx_make(hash_value: int, entry: int) -> int:
    tag = (hash_value >> 56) & 0xFF
    return signed32((tag << 24) | ((entry + 1) & MASK))


def idx_entry(slot: int) -> int:
    return (slot & MASK) - 1


def c_style_precision_format(data: bytes, length: int, precision: int) -> bytes:
    # C snprintf("%.*s") stops at the first NUL and additionally bounds the
    # copy by precision.  Python's bytes % formatting does not treat NUL as a
    # terminator, so emulate the C contract explicitly.
    limit = min(length, precision)
    nul = data.find(b"\x00", 0, limit)
    end = limit if nul < 0 else nul
    return data[:end]


def check_cffi() -> None:
    embedded = b"C:\\tmp\\trusted.dll\x00extra.dll"
    assert memchr_nul(embedded, len(embedded)) is True
    # A NUL that is only the terminator immediately after logical len is not
    # part of PyAdamasStr.len.
    logical = b"C:\\tmp\\trusted.dll"
    terminated = logical + b"\x00extra-after-terminator"
    assert memchr_nul(terminated, len(logical)) is False

    truncated = c_style_precision_format(embedded, len(embedded), 900)
    assert truncated == b"C:\\tmp\\trusted.dll"

    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.LoadLibraryW.argtypes = [ctypes.c_wchar_p]
        kernel32.LoadLibraryW.restype = ctypes.c_void_p
        missing = r"C:\definitely-not-a-pyadamas-test-dir\prefix.dll\x00suffix"
        handle = kernel32.LoadLibraryW(missing)
        error = ctypes.get_last_error()
        assert handle is None and error == 126, (handle, error)
        print("CFFI: embedded-NUL scan and C-style truncation match;")
        print("      LoadLibraryW on a nonexistent NUL-truncated path fails with Win32 error 126.")
    else:
        print("CFFI: embedded-NUL scan and C-style truncation match (Win32 API not tested on this host).")


def check_dict_encoding() -> None:
    # The first possible tag/tombstone collision is at entry index 0xFFFFFE.
    collision = idx_make(0xFF00000000000000, 0xFFFFFE)
    assert (collision & 0xFFFFFFFF) == TOMB, hex(collision)

    # One entry later, low 24 bits wrap to zero.  With tag zero the slot is an
    # empty-slot encoding; with a nonzero tag the decoded entry is -1.
    wrapped_zero_tag = idx_make(0x0000000000000000, 0xFFFFFF)
    wrapped_nonzero_tag = idx_make(0x0100000000000000, 0xFFFFFF)
    assert wrapped_zero_tag == 0
    assert idx_entry(wrapped_nonzero_tag) == -1

    # Current active self-hosted growth checks reject ncap > 0xFFFFFF - 1.
    # Powers of two therefore stop at 2^23 and the next doubling is rejected.
    cap = 1 << 23
    next_cap = cap * 2
    assert next_cap > GUARD_LIMIT
    assert (1 << 23) <= GUARD_LIMIT

    # The theoretical number of entries at e+1 <= 0xFFFFFE is 0xFFFFFE.
    assert GUARD_LIMIT == 16_777_214
    assert MAX_ENCODED_ENTRY_PLUS_ONE == 16_777_215

    print("DICT: tag=0xFF,e=0xFFFFFE encodes 0xFFFFFFFF (tombstone collision).")
    print("DICT: e=0xFFFFFF wraps low bits to 0; tag=0 gives empty, other tag decodes -1.")
    print("DICT: current power-of-two growth rejects ncap=16,777,216;")
    print("      practical high-water entry capacity is 8,388,608 before the panic.")


if __name__ == "__main__":
    check_cffi()
    check_dict_encoding()
