"""In-memory text and binary streams.

StringIO and BytesIO implement the file protocol surface (read, readline,
readlines, write, writelines, seek, tell, truncate, flush, close, getvalue, the
closed attribute and the context manager protocol) with CPython's sizes and
whence values. The module also exports SEEK_SET/SEEK_CUR/SEEK_END,
DEFAULT_BUFFER_SIZE and UnsupportedOperation. With PYADAMAS_LANG_GAPS=1 the
file annotation accepts FileLike (any class with read/write methods), so
csv.reader and csv.writer reach StringIO/BytesIO directly through the runtime
pa_filelike_* dispatch. fileno() raises UnsupportedOperation and isatty()
returns False. BytesIO.seek accepts nonzero relative offsets like CPython
binary streams, while StringIO rejects nonzero cur/end-relative seeks like
CPython text streams.

Known limits of the pyadamas representation:
- str and bytes are immutable code-point sequences, so write() rebuilds the
  buffer by slicing: O(n) per call where CPython amortizes to O(1). The
  functional contract is identical.
- bytes and str share a runtime representation, but the type checker catches a
  mix: BytesIO.write(str) is a compile-time error (expected bytes, got str)
  where CPython raises TypeError at run time. Neither accepts the call, only
  the error timing differs.
- detach/getbuffer/readinto are not supported (pa has no writable buffer
  primitive).
- truncate(size) uses an internal sentinel default to distinguish an omitted
  size from an explicit negative one: truncate() uses the current pos and
  truncate(-1) raises ValueError, as in CPython.
- The newline argument performs no translation: StringIO always behaves like
  newline="\\n", writing verbatim and splitting reads on \\n. CPython's \\r\\n
  translation is not implemented.
"""


SEEK_SET: int = 0
SEEK_CUR: int = 1
SEEK_END: int = 2
DEFAULT_BUFFER_SIZE: int = 8192


class UnsupportedOperation(OSError, ValueError):
    pass


class StringIO:
    """In-memory text stream.

    The initial value is optional; write overwrites or appends from the current
    pos.
    """

    _buf: str
    _parts: list[str]
    _parts_len: int
    _pos: int
    _closed: bool

    def __init__(self, initial_value: str = "") -> None:
        self._buf = initial_value
        self._parts = []
        self._parts_len = 0
        self._pos = 0
        self._closed = False

    def _flush_parts(self) -> None:
        if len(self._parts) > 0:
            if len(self._parts) == 1:
                self._buf = self._parts[0]
            else:
                self._buf = "".join(self._parts)
            self._parts = []
            self._parts_len = 0

    def _check(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file")

    @property
    def closed(self) -> bool:
        return self._closed

    def read(self, size: int = -1) -> str:
        self._check()
        self._flush_parts()
        n: int = len(self._buf)
        if self._pos >= n:
            return ""
        end: int = n
        if size >= 0 and self._pos + size < n:
            end = self._pos + size
        s: str = self._buf[self._pos:end]
        self._pos = end
        return s

    # Iterator protocol (CPython's IOBase shape): __iter__ returns self and
    # __next__ is readline, with an empty string ending the iteration.
    #
    # Older lowering layers accepted only "__iter__ returns a builtin container
    # or a generator", so this was once written as a generator method; user
    # class iterators work now, so returning self restores the standard form
    # and makes `iter(sio) is sio` hold.
    def __iter__(self):
        return self

    def __next__(self) -> str:
        self._check()
        line: str = self.readline()
        if len(line) == 0:
            raise StopIteration()
        return line

    def readline(self, size: int = -1) -> str:
        self._check()
        self._flush_parts()
        n: int = len(self._buf)
        if self._pos >= n:
            return ""
        nl: int = self._buf.find("\n", self._pos)
        end: int = n
        if nl >= 0:
            end = nl + 1
        if size >= 0 and self._pos + size < end:
            end = self._pos + size
        s: str = self._buf[self._pos:end]
        self._pos = end
        return s

    def readlines(self, hint: int = -1) -> list[str]:
        self._check()
        out: list[str] = []
        total: int = 0
        while True:
            line: str = self.readline()
            if len(line) == 0:
                break
            out.append(line)
            total += len(line)
            if hint >= 0 and total >= hint:
                break
        return out

    def write(self, s: str) -> int:
        self._check()
        n: int = len(s)
        if n == 0:
            return 0
        bl: int = self._parts_len if len(self._parts) > 0 else len(self._buf)
        if self._pos >= bl:
            if len(self._parts) == 0 and len(self._buf) > 0:
                self._parts.append(self._buf)
                self._parts_len = len(self._buf)
                self._buf = ""
            if self._pos > bl:
                pad: str = "\x00" * (self._pos - bl)
                self._parts.append(pad)
                self._parts_len += len(pad)
            self._parts.append(s)
            self._parts_len += n
            self._pos += n
            return n
        self._flush_parts()
        buf: str = self._buf
        bl = len(buf)
        end: int = self._pos + n
        if end > bl:
            end = bl
        self._buf = buf[:self._pos] + s + buf[end:]
        self._pos += n
        return n

    def writelines(self, lines: list[str]) -> None:
        self._check()
        for line in lines:
            self.write(line)

    def seek(self, offset: int, whence: int = 0) -> int:
        self._check()
        # CPython StringIO/BytesIO rule: whence 1/2 accept only offset 0 (a
        # nonzero cur/end relative seek raises OSError, with the same message).
        if whence != 0 and whence != 1 and whence != 2:
            raise ValueError("Invalid whence (" + str(whence) + ", should be 0, 1 or 2)")
        if whence != 0 and offset != 0:
            raise OSError("Can't do nonzero cur-relative seeks")
        base: int = 0
        if whence == 1:
            base = self._pos
        elif whence == 2:
            base = self._parts_len if len(self._parts) > 0 else len(self._buf)
        p: int = base + offset
        if p < 0:
            raise ValueError("Negative seek position " + str(p))
        self._pos = p
        return p

    def tell(self) -> int:
        self._check()
        return self._pos

    def truncate(self, size: int = -2147483648) -> int:
        self._check()
        self._flush_parts()
        s: int = size
        if size == -2147483648:
            s = self._pos
        if s < 0:
            raise ValueError("Negative size value " + str(s))
        if s < len(self._buf):
            self._buf = self._buf[:s]
        return s

    def readable(self) -> bool:
        self._check()
        return True

    def writable(self) -> bool:
        self._check()
        return True

    def seekable(self) -> bool:
        self._check()
        return True

    def isatty(self) -> bool:
        self._check()
        return False

    def fileno(self) -> int:
        self._check()
        raise UnsupportedOperation("fileno")

    def flush(self) -> None:
        self._check()

    def close(self) -> None:
        self._closed = True

    def getvalue(self) -> str:
        self._check()
        self._flush_parts()
        return self._buf

    def __enter__(self) -> StringIO:
        return self

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        self.close()
        return False


class BytesIO:
    """In-memory binary stream, StringIO's contract backed by bytes."""

    _buf: bytes
    _parts: list[bytes]
    _parts_len: int
    _pos: int
    _closed: bool

    def __init__(self, initial_value: bytes = b"") -> None:
        self._buf = initial_value
        self._parts = []
        self._parts_len = 0
        self._pos = 0
        self._closed = False

    def _flush_parts(self) -> None:
        if len(self._parts) > 0:
            if len(self._parts) == 1:
                self._buf = self._parts[0]
            else:
                self._buf = b"".join(self._parts)
            self._parts = []
            self._parts_len = 0

    def _check(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file")

    @property
    def closed(self) -> bool:
        return self._closed

    def read(self, size: int = -1) -> bytes:
        self._check()
        self._flush_parts()
        n: int = len(self._buf)
        if self._pos >= n:
            return b""
        end: int = n
        if size >= 0 and self._pos + size < n:
            end = self._pos + size
        s: bytes = self._buf[self._pos:end]
        self._pos = end
        return s

    def readline(self, size: int = -1) -> bytes:
        self._check()
        self._flush_parts()
        n: int = len(self._buf)
        if self._pos >= n:
            return b""
        nl: int = self._buf.find(b"\n", self._pos)
        end: int = n
        if nl >= 0:
            end = nl + 1
        if size >= 0 and self._pos + size < end:
            end = self._pos + size
        s: bytes = self._buf[self._pos:end]
        self._pos = end
        return s

    def readlines(self, hint: int = -1) -> list[bytes]:
        self._check()
        out: list[bytes] = []
        total: int = 0
        while True:
            line: bytes = self.readline()
            if len(line) == 0:
                break
            out.append(line)
            total += len(line)
            if hint >= 0 and total >= hint:
                break
        return out

    def write(self, s: bytes) -> int:
        self._check()
        n: int = len(s)
        if n == 0:
            return 0
        bl: int = self._parts_len if len(self._parts) > 0 else len(self._buf)
        if self._pos >= bl:
            if len(self._parts) == 0 and len(self._buf) > 0:
                self._parts.append(self._buf)
                self._parts_len = len(self._buf)
                self._buf = b""
            if self._pos > bl:
                pad: bytes = b"\x00" * (self._pos - bl)
                self._parts.append(pad)
                self._parts_len += len(pad)
            self._parts.append(s)
            self._parts_len += n
            self._pos += n
            return n
        self._flush_parts()
        buf: bytes = self._buf
        bl = len(buf)
        end: int = self._pos + n
        if end > bl:
            end = bl
        self._buf = buf[:self._pos] + s + buf[end:]
        self._pos += n
        return n

    def writelines(self, lines: list[bytes]) -> None:
        self._check()
        for line in lines:
            self.write(line)

    def seek(self, offset: int, whence: int = 0) -> int:
        self._check()
        # CPython BytesIO is a binary stream: whence 0/1/2 all take any offset.
        if whence != 0 and whence != 1 and whence != 2:
            raise ValueError("Invalid whence (" + str(whence) + ", should be 0, 1 or 2)")
        base: int = 0
        if whence == 1:
            base = self._pos
        elif whence == 2:
            base = self._parts_len if len(self._parts) > 0 else len(self._buf)
        p: int = base + offset
        if p < 0:
            raise ValueError("Negative seek position " + str(p))
        self._pos = p
        return p

    def tell(self) -> int:
        self._check()
        return self._pos

    def truncate(self, size: int = -2147483648) -> int:
        self._check()
        self._flush_parts()
        s: int = size
        if size == -2147483648:
            s = self._pos
        if s < 0:
            raise ValueError("Negative size value " + str(s))
        if s < len(self._buf):
            self._buf = self._buf[:s]
        return s

    def readable(self) -> bool:
        self._check()
        return True

    def writable(self) -> bool:
        self._check()
        return True

    def seekable(self) -> bool:
        self._check()
        return True

    def isatty(self) -> bool:
        self._check()
        return False

    def fileno(self) -> int:
        self._check()
        raise UnsupportedOperation("fileno")

    def flush(self) -> None:
        self._check()

    def close(self) -> None:
        self._closed = True

    def getvalue(self) -> bytes:
        self._check()
        self._flush_parts()
        return self._buf

    def __enter__(self) -> BytesIO:
        return self

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        self.close()
        return False