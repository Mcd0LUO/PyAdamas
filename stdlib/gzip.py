"""gzip compression on top of the system zlib, byte-identical to CPython.

Raw deflate/inflate goes through the C glue in stdlib/gzip_glue.c (cimport zlib,
linked against z); the gzip header and trailer are assembled and verified in
Python following the CPython gzip module. compress defaults to mtime=0 (as in
CPython 3.11+, so output is reproducible); the OS byte is 255 and XFL follows the
level (9 -> 2, <2 -> 4, else 0), matching CPython byte for byte.

Covers compress / decompress / open / GzipFile (read/readline/readlines/write/
close/flush/tell/readable/writable/__enter__/__exit__/iteration).

Semantic boundaries:
- GzipFile unpacks the whole file on read and compresses once on close (CPython
  streams), so memory is proportional to the file size; use a bridge for very
  large files.
- open accepts r/rb/w/wb/rt/wt; create/append modes (x/xb/a/ab) and fileobj are
  not supported. In binary mode the encoding/errors/newline parameters are
  ignored (CPython raises).
- compress takes mtime as an int only (CPython's None = current time is not
  supported).
- Text mode uses utf-8 (encoding/errors may be passed) and reading folds \r\n/\r
  to \n.
- zlib.error messages for corrupt streams (invalid distance and similar) are not
  guaranteed to match CPython word for word.
- seek is not implemented; tell reports the read position or the bytes written.
"""

import zlib as _zlib
cimport zlib as _cz
import _gzipio
from typing import cast


class BadGzipFile(OSError):
    pass


_FTEXT: int = 1
_FHCRC: int = 2
_FEXTRA: int = 4
_FNAME: int = 8
_FCOMMENT: int = 16

_EOF_MSG: str = "Compressed file ended before the end-of-stream marker was reached"


def _le32(n: int) -> bytes:
    return bytes([n & 255, (n >> 8) & 255, (n >> 16) & 255, (n >> 24) & 255])


def _read_le32(data: bytes, pos: int) -> int:
    return data[pos] | (data[pos + 1] << 8) | (data[pos + 2] << 16) | (data[pos + 3] << 24)


def _bytes_repr(b: bytes) -> str:
    """repr of bytes for error messages: printable ASCII as is, everything else as \\xNN."""
    out = "b'"
    i = 0
    while i < len(b):
        c = b[i]
        if c == 39:
            out += "\'"
        elif c == 92:
            out += "\\"
        elif c >= 32 and c < 127:
            out += chr(c)
        else:
            h = hex(c)[2:]
            if len(h) < 2:
                h = "0" + h
            out += "\\x" + h
        i += 1
    return out + "'"


def _deflate(data: bytes, level: int) -> bytes:
    n = len(data)
    cap = n + n // 1000 + 128
    while True:
        out = bytes(cap)
        ol: list[int] = [0]
        rc = _cz.deflate_raw(data, n, out, cap, level, ol)
        if rc >= 0:
            return out[:rc]
        if rc == -1:
            cap = cap * 2
            continue
        if rc == -2:
            raise _zlib.error("Bad compression level")
        raise _zlib.error("Error %d while compressing data" % rc)


def _inflate(src: bytes) -> tuple[bytes, int]:
    """Raw inflate; return (bytes produced, input bytes consumed). Truncated input raises EOFError."""
    n = len(src)
    cap = n * 4
    if cap < 1024:
        cap = 1024
    while True:
        out = bytes(cap)
        ol: list[int] = [0]
        iu: list[int] = [0]
        rc = _cz.inflate_raw(src, n, out, cap, ol, iu)
        if rc == 1:
            return (out[:ol[0]], iu[0])
        if rc == 0 and ol[0] == cap and cap < (1 << 34):
            cap = cap * 2
            continue
        if rc == -3:
            raise _zlib.error("Error -3 while decompressing data: incorrect header check")
        raise EOFError(_EOF_MSG)


def compress(data: bytes, compresslevel: int = 9, *, mtime: int = 0) -> bytes:
    if compresslevel < 0 or compresslevel > 9:
        raise _zlib.error("Bad compression level")
    xfl = 0
    if compresslevel == 9:
        xfl = 2
    elif compresslevel < 2:
        xfl = 4
    header = b"\x1f\x8b\x08\x00" + _le32(mtime) + bytes([xfl, 255])
    body = _deflate(data, compresslevel)
    crc = _zlib.crc32(data)
    return header + body + _le32(crc) + _le32(len(data) & 0xFFFFFFFF)


def _skip_to_nul(data: bytes, pos: int) -> int:
    while pos < len(data) and data[pos] != 0:
        pos += 1
    if pos < len(data):
        pos += 1
    return pos


def _decompress_members(data: bytes, detailed: bool) -> bytes:
    parts: list[bytes] = []
    while len(data) > 0:
        if len(data) < 2 or data[0] != 0x1F or data[1] != 0x8B:
            raise BadGzipFile("Not a gzipped file (" + _bytes_repr(data[:2]) + ")")
        if len(data) < 10:
            raise EOFError(_EOF_MSG)
        if data[2] != 8:
            raise BadGzipFile("Unknown compression method")
        flag = data[3]
        pos = 10
        if flag & _FEXTRA:
            if pos + 2 > len(data):
                raise EOFError(_EOF_MSG)
            xlen = data[pos] | (data[pos + 1] << 8)
            pos += 2
            if pos + xlen > len(data):
                raise EOFError(_EOF_MSG)
            pos += xlen
        if flag & _FNAME:
            pos = _skip_to_nul(data, pos)
        if flag & _FCOMMENT:
            pos = _skip_to_nul(data, pos)
        if flag & _FHCRC:
            if pos + 2 > len(data):
                raise EOFError(_EOF_MSG)
            pos += 2
        src = data[pos:]
        produced, used = _inflate(src)
        if len(src) - used < 8:
            raise EOFError(_EOF_MSG)
        tpos = pos + used
        crc = _read_le32(data, tpos)
        isize = _read_le32(data, tpos + 4)
        got = _zlib.crc32(produced)
        if crc != got:
            if detailed:
                raise BadGzipFile("CRC check failed %s != %s" % (hex(crc), hex(got)))
            raise BadGzipFile("CRC check failed")
        if isize != (len(produced) & 0xFFFFFFFF):
            raise BadGzipFile("Incorrect length of data produced")
        parts.append(produced)
        data = data[tpos + 8:]
        k = 0
        while k < len(data) and data[k] == 0:
            k += 1
        data = data[k:]
    if len(parts) == 1:
        return parts[0]
    # One b"".join allocation; accumulating segment by segment was a quadratic curve
    return b"".join(parts)


def decompress(data: bytes) -> bytes:
    return _decompress_members(data, False)


def _universal(s: str) -> str:
    return s.replace("\r\n", "\n").replace("\r", "\n")


class GzipFile:
    """gzip file handle (whole-file read and write semantics; see the module documentation)."""
    name: str
    closed: bool
    _mode: str
    _text: bool
    _encoding: str
    _errors: str
    _level: int
    _mtime: int
    _rbuf: bytes
    _rpos: int
    _tbuf: str
    _tpos: int
    _loaded: bool
    _tloaded: bool
    _wparts: list[bytes]
    _wlen: int

    def __init__(self, filename: str, mode: str = "rb", compresslevel: int = 9,
                 mtime: int = 0, encoding: str = "utf-8", errors: str = "strict") -> None:
        m = mode
        if m == "r":
            m = "rb"
        elif m == "w":
            m = "wb"
        if m != "rb" and m != "wb":
            raise ValueError("Invalid mode: '" + mode + "'")
        self.name = filename
        self.closed = False
        self._mode = m
        self._text = False
        self._encoding = encoding
        self._errors = errors
        self._level = compresslevel
        self._mtime = mtime
        self._rbuf = b""
        self._rpos = 0
        self._tbuf = ""
        self._tpos = 0
        self._loaded = False
        self._tloaded = False
        self._wparts = []
        self._wlen = 0

    def _load(self) -> None:
        if self._loaded:
            return
        raw = _gzipio.read_bin(self.name)
        self._rbuf = _decompress_members(raw, True)
        self._loaded = True

    def _load_text(self) -> str:
        self._load()
        if not self._tloaded:
            self._tbuf = _universal(self._rbuf.decode(self._encoding, self._errors))
            self._tloaded = True
        return self._tbuf

    def readable(self) -> bool:
        return self._mode == "rb"

    def writable(self) -> bool:
        return self._mode == "wb"

    def read(self, size: int = -1) -> object:
        if self.closed:
            raise ValueError("I/O operation on closed file")
        if not self.readable():
            raise OSError("[Errno 9] read() on write-only GzipFile object")
        if self._text:
            ts = self._load_text()
            nts = len(ts)
            endt = nts
            if size >= 0 and self._tpos + size < nts:
                endt = self._tpos + size
            cht = ts[self._tpos:endt]
            self._tpos = endt
            return cht
        self._load()
        n = len(self._rbuf)
        end = n
        if size >= 0 and self._rpos + size < n:
            end = self._rpos + size
        chunk = self._rbuf[self._rpos:end]
        self._rpos = end
        return chunk

    def readline(self, size: int = -1) -> object:
        if self.closed:
            raise ValueError("I/O operation on closed file")
        if not self.readable():
            raise OSError("[Errno 9] readline() on write-only GzipFile object")
        if self._text:
            ts2 = self._load_text()
            nts2 = len(ts2)
            if self._tpos >= nts2:
                return ""
            nl2 = ts2.find("\n", self._tpos)
            endt2 = nts2
            if nl2 >= 0:
                endt2 = nl2 + 1
            if size >= 0 and self._tpos + size < endt2:
                endt2 = self._tpos + size
            cht2 = ts2[self._tpos:endt2]
            self._tpos = endt2
            return cht2
        self._load()
        n = len(self._rbuf)
        if self._rpos >= n:
            return b""
        nl = self._rbuf.find(b"\n", self._rpos)
        end = n
        if nl >= 0:
            end = nl + 1
        if size >= 0 and self._rpos + size < end:
            end = self._rpos + size
        chunk = self._rbuf[self._rpos:end]
        self._rpos = end
        return chunk

    def readlines(self) -> list[object]:
        out: list[object] = []
        while True:
            line = self.readline()
            if self._text:
                s: str = cast(str, line)
                if len(s) == 0:
                    break
            else:
                b: bytes = cast(bytes, line)
                if len(b) == 0:
                    break
            out.append(line)
        return out

    def __iter__(self) -> list[object]:
        return self.readlines()

    def write(self, data: object) -> int:
        if self.closed:
            raise ValueError("I/O operation on closed file")
        if not self.writable():
            raise OSError("[Errno 9] write() on read-only GzipFile object")
        if self._text:
            s: str = cast(str, data)
            b = s.encode(self._encoding, self._errors)
            self._wparts.append(b)
            self._wlen += len(b)
            return len(s)
        b2: bytes = cast(bytes, data)
        self._wparts.append(b2)
        self._wlen += len(b2)
        return len(b2)

    def tell(self) -> int:
        if self.readable():
            if self._text:
                return self._tpos
            return self._rpos
        return self._wlen

    def flush(self) -> None:
        pass

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.writable():
            payload = b""
            for p in self._wparts:
                payload = payload + p
            comp = compress(payload, self._level, mtime=self._mtime)
            _gzipio.write_bin(self.name, comp)

    def __enter__(self) -> "GzipFile":
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> bool:
        self.close()
        return False


def open(filename: str, mode: str = "rb", compresslevel: int = 9,
         encoding: str = "utf-8", errors: str = "strict", newline: str = "") -> GzipFile:
    if "t" in mode and "b" in mode:
        raise ValueError("Invalid mode: '" + mode + "'")
    ncreate = 0
    if "r" in mode:
        ncreate += 1
    if "w" in mode:
        ncreate += 1
    if "x" in mode:
        ncreate += 1
    if "a" in mode:
        ncreate += 1
    if ncreate != 1:
        raise ValueError("must have exactly one of create/read/write/append mode")
    gz = mode.replace("t", "")
    text = "t" in mode
    if gz != "r" and gz != "rb" and gz != "w" and gz != "wb":
        raise ValueError("gzip mode '" + mode + "' is not supported yet (use r/rb/w/wb/rt/wt)")
    f = GzipFile(filename, gz, compresslevel, 0, encoding, errors)
    f._text = text
    return f
