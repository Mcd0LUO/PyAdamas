"""Internal binary IO helpers for the gzip module.

Kept in a separate module because gzip.py defines its own `open` that shadows
the builtin, so raw file reads and writes must live where `open` is not
shadowed.
"""

from typing import cast


def read_bin(path: str) -> bytes:
    f = open(path, "rb")
    data: bytes = cast(bytes, f.read())
    f.close()
    return data


def write_bin(path: str, data: bytes) -> None:
    f = open(path, "wb")
    f.write(cast(str, data))
    f.close()
