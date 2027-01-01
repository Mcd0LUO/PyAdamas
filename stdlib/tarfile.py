"""Read and write tar archives, implementing ustar headers only.

Pure Python subset of CPython's `tarfile` with no extra C glue: ustar
(POSIX.1-1988) header parsing and generation, 512-byte blocks and octal
checksums. Reads and writes go through a fileobj (BytesIO or a real file) or a
path, with transparent gzip (r:gz/w:gz via stdlib/gzip). Everything is done in
source: octal integer arithmetic for numeric fields, byte-wise checksum sums and
prefix splitting for long names. The byte surface of read-only files uses
_gzipio, while stat/readlink/symlink/utime reuse the existing stdlib/_shutilc
glue.

Coverage: TarInfo (fields, isfile/isdir/issym/islnk/isdev predicates,
frombuf/tobuf), TarFile (r/w/a/x, getmembers/getnames/getmember, extractfile,
add/addfile/gettarinfo, extract/extractall, close, context manager, iteration),
open/is_tarfile, the USTAR_FORMAT/GNU_FORMAT/PAX_FORMAT constants, and the
TarError/ReadError/CompressionError/ExtractError/HeaderError exception family.

Behavior boundaries:
- Whole-archive I/O (the same shape as zipfile/GzipFile): a read loads the whole
  archive into memory, a write buffers every block and flushes once in close()
  (two all-zero end blocks plus padding to RECORDSIZE, byte-identical to
  CPython). Memory grows with archive size; streaming and very large archives
  are not implemented.
- ustar output only: DEFAULT_FORMAT is PAX_FORMAT (the CPython value), but
  writing always emits ustar headers and never GNU/PAX extension headers
  (L/K/x/g). Short ASCII names are written **byte-identically** to CPython's
  default output; long names are split at '/' into prefix(155)+name(100) (as
  CPython USTAR_FORMAT) and raise ValueError("name is too long") when they
  cannot be split, and a linkname above 100 bytes raises ValueError too. The
  read side supports ustar, GNU long names and long links (L/K, stackable) and
  pax x/g headers (path/linkpath/size/mtime/uid/gid/uname/gname); sparse files
  (S) and Solaris X headers are not parsed and count as unknown types.
- gzip is the only compression: the ":gz" suffix after r/w/x/a (stdlib/gzip,
  written with mtime=0 for reproducibility; the compressed bytes need not match
  CPython, but the payload decompresses byte-identically). bz2/xz/zst raise
  CompressionError, r:*/r sniff the magic number, and a:gz is not supported.
- Numeric fields are int64: the write side uses octal ustar fields capped at
  8**(digits-1) and raises ValueError("overflow in number field") beyond that
  (CPython switches to base-256 in GNU format); the read side accepts base-256
  (0o200/0o377 prefix) but raises InvalidHeaderError past 63 bits (CPython is
  arbitrary precision). pax mtime is read as an int (CPython uses float).
- Metadata is limited to the visible side of lstat: _shutilc.stat only yields
  mode/mtime/size/kind, so uid/gid are always 0 and uname/gname stay empty
  (CPython records the real owner). add() does not merge hard links (there is no
  inode to compare), so LNKTYPE only shows up in hand-built TarInfo objects.
- No extraction filtering: CPython 3.12+ data_filter is not implemented, and
  there are no filter parameters beyond filter=/numeric_owner=/set_attrs
  (extract/extractall write the file, then chmod and utime it). Names are
  sanitized first (strip leading separators/drives, treat both '/' and '\\' as
  separators and drop ''/'.'/'..' components), so a member such as `../x` lands
  under the extraction root instead of raising OutsideDestinationError.
  Extraction refuses existing symlink ancestors, a symlink at a regular member's
  destination, and symlink targets that resolve above the extraction root.
  uid/gid are never applied (no chown).
- Stream modes: r| and w| behave like plain r/w (whole-archive I/O) and do not
  emulate _Stream chunking. `ignore_zeros` only skips zero blocks and keeps
  reading, and it must be given to `open(..., ignore_zeros=True)` because parsing
  happens during construction, so assigning it later has no effect; the "skip
  garbage blocks" half is not implemented. `debuglevel`/`errorlevel` exist but
  drive no output (list() is not implemented).
- Errors surface earlier: a bad archive raises ReadError in open() rather than on
  the first getmembers(); r/r:* wrap the first header error in
  ReadError("file could not be opened successfully: ..."), while an explicit
  compression mode keeps the original InvalidHeaderError (as in CPython).
  Operations after close() raise OSError("TarFile is closed") and a mismatched
  mode raises OSError("bad operation for mode 'w'") (as in CPython 3.14).
- Exception types match, messages do not: ReadError/CompressionError/
  ExtractError/HeaderError etc. share CPython's names and inheritance, while the
  messages are reasonable text. is_tarfile returns False for a missing path
  (CPython 3.14 leaks FileNotFoundError).
- Language gating: this source compiles with PYADAMAS_LANG_GAPS both on and off.
  The path API (open(path)/add/extract/extractall/addfile_bytes/extractfile)
  works with gating off; only `fileobj=BytesIO` (relaxed arguments for the file
  protocol) requires gating on.
- Static typing limits (the pa language surface): extractfile is statically typed
  to return BytesIO, and directory/device members yield an empty BytesIO
  (CPython returns None); gettarinfo raises ValueError for fifo/device/socket
  (CPython returns None so add() skips them). Calling a classmethod through the
  module-qualified name of an imported class (`tarfile.TarInfo.frombuf`) is not
  supported: use `from tarfile import TarInfo` and then `TarInfo.frombuf`. For
  the same reason do not annotate a parameter with an imported class
  (`f: TarFile`); use a local variable or object plus a cast.
"""

import os
import os.path as _osp
import _gzipio
import gzip as _gzip
from io import BytesIO
cimport _shutilc as _sc
from typing import cast


# -- constants (same values as CPython 3.14; type constants are bytes) --
NUL: bytes = b"\x00"
BLOCKSIZE: int = 512
RECORDSIZE: int = BLOCKSIZE * 20

GNU_MAGIC: bytes = b"ustar  \x00"
POSIX_MAGIC: bytes = b"ustar\x00" + b"00"

LENGTH_NAME: int = 100
LENGTH_LINK: int = 100
LENGTH_PREFIX: int = 155

REGTYPE: bytes = b"0"
AREGTYPE: bytes = b"\x00"
LNKTYPE: bytes = b"1"
SYMTYPE: bytes = b"2"
CHRTYPE: bytes = b"3"
BLKTYPE: bytes = b"4"
DIRTYPE: bytes = b"5"
FIFOTYPE: bytes = b"6"
CONTTYPE: bytes = b"7"

GNUTYPE_LONGNAME: bytes = b"L"
GNUTYPE_LONGLINK: bytes = b"K"
GNUTYPE_SPARSE: bytes = b"S"

XHDTYPE: bytes = b"x"
XGLTYPE: bytes = b"g"

USTAR_FORMAT: int = 0
GNU_FORMAT: int = 1
PAX_FORMAT: int = 2
# Same value as CPython (PAX): short ASCII names are written byte-identically to
# CPython's default output, but ustar is the only encoding implemented here (no
# pax extension headers); see the module docstring.
DEFAULT_FORMAT: int = PAX_FORMAT

ENCODING: str = "utf-8"

# Types treated as plain file data.
REGULAR_TYPES: tuple[bytes, bytes, bytes, bytes] = (REGTYPE, AREGTYPE, CONTTYPE, GNUTYPE_SPARSE)
SUPPORTED_TYPES: tuple[bytes, bytes, bytes, bytes, bytes, bytes, bytes, bytes, bytes, bytes, bytes, bytes] = (
    REGTYPE, AREGTYPE, LNKTYPE, SYMTYPE, DIRTYPE, FIFOTYPE,
    CONTTYPE, CHRTYPE, BLKTYPE, GNUTYPE_LONGNAME, GNUTYPE_LONGLINK, GNUTYPE_SPARSE,
)


# A bytes-in-tuple membership test reports bytes produced by slicing as unequal
# (the native fast path compares pointer and length; a known runtime issue
# recorded in docs), so everything here uses explicit == instead of `in`. The
# predicates below exist for that reason.
def _is_regular_type(t: bytes) -> bool:
    return t == REGTYPE or t == AREGTYPE or t == CONTTYPE or t == GNUTYPE_SPARSE


def _is_supported_type(t: bytes) -> bool:
    return (t == REGTYPE or t == AREGTYPE or t == LNKTYPE or t == SYMTYPE
            or t == DIRTYPE or t == FIFOTYPE or t == CONTTYPE or t == CHRTYPE
            or t == BLKTYPE or t == GNUTYPE_LONGNAME or t == GNUTYPE_LONGLINK
            or t == GNUTYPE_SPARSE)

# Header field names in CPython USTAR_FORMAT offset order (name, width).
_FIELD_NAMES: tuple[str, str, str, str, str, str, str, str, str, str, str, str, str, str, str] = (
    "name", "mode", "uid", "gid", "size", "mtime", "chksum", "typeflag",
    "linkname", "magic", "version", "uname", "gname", "devmajor", "devminor",
)


# -- exception family --
class TarError(Exception):
    pass


class ReadError(TarError):
    pass


class CompressionError(TarError):
    pass


class StreamError(TarError):
    pass


class ExtractError(TarError):
    pass


class HeaderError(TarError):
    pass


class InvalidHeaderError(HeaderError):
    pass


class EmptyHeaderError(HeaderError):
    pass


class TruncatedHeaderError(HeaderError):
    pass


class EOFHeaderError(HeaderError):
    pass


# -- field encoding and decoding --
def _stn(s: str, length: int) -> bytes:
    """Encode str into a fixed-width NUL-padded byte string (truncated on bytes)."""
    enc: bytes = s.encode(ENCODING)
    n: int = len_bytes(enc)
    if n > length:
        return enc[:length]
    if n < length:
        return enc + NUL * (length - n)
    return enc


def _nts(b: bytes) -> str:
    """Decode a NUL-terminated fixed-width field to str (invalid UTF-8 replaced)."""
    p: int = b.find(NUL)
    if p >= 0:
        b = b[:p]
    return b.decode(ENCODING, "replace")


def _nti(b: bytes) -> int:
    """Decode a numeric field: octal ASCII, or base-256 with a 0o200/0o377 lead."""
    n: int = len_bytes(b)
    if n == 0:
        return 0
    c: int = b[0]
    if c == 0o200 or c == 0o377:
        digits: int = n - 1
        if digits > 7:
            raise InvalidHeaderError("base-256 number field out of int64 range")
        v: int = 0
        i: int = 1
        while i < n:
            v = (v << 8) + b[i]
            i += 1
        if c == 0o377:
            v = v - (1 << (8 * digits))
        return v
    s: str = _nts(b).strip()
    if len(s) == 0:
        return 0
    try:
        return int(s, 8)
    except ValueError:
        raise InvalidHeaderError("invalid header")


def _oct(v: int, width: int) -> str:
    """Render a non-negative int as a width-digit octal string (no dynamic width)."""
    s: str = ""
    x: int = v
    while x > 0:
        s = str(x % 8) + s
        x = x // 8
    if len(s) == 0:
        s = "0"
    while len(s) < width:
        s = "0" + s
    return s


def _itn(v: int, digits: int) -> bytes:
    """Encode an int as an octal numeric field (digits includes the trailing NUL).

    Raises ValueError when the value does not fit.
    """
    limit: int = 8 ** (digits - 1)
    if v < 0 or v >= limit:
        raise ValueError("overflow in number field")
    return _oct(v, digits - 1).encode("ascii") + NUL


def _stn_magic() -> bytes:
    return POSIX_MAGIC


def _calc_chksums(buf: bytes) -> tuple[int, int]:
    """Return (unsigned checksum, signed checksum), skipping the chksum field."""
    unsigned: int = 0
    signed: int = 0
    i: int = 0
    n: int = len_bytes(buf)
    while i < n:
        if i < 148 or i > 155:
            c: int = buf[i]
            unsigned += c
            if c > 127:
                signed += c - 256
            else:
                signed += c
        i += 1
    # The chksum field itself counts as 8 spaces.
    unsigned += 8 * 32
    signed += 8 * 32
    return (unsigned, signed)


def _roundup(n: int, bs: int) -> int:
    blocks: int = n // bs
    if n % bs > 0:
        blocks += 1
    return blocks * bs


def _posix_split_name(name: str) -> tuple[str, str]:
    """Split a long name at '/' into (prefix <= 155, name <= 100).

    Raises ValueError when the name cannot be split.
    """
    components: list[str] = name.split("/")
    i: int = 1
    prefix: str = ""
    rest: str = name
    while i < len(components):
        prefix = "/".join(components[:i])
        rest = "/".join(components[i:])
        if len_bytes(prefix.encode(ENCODING)) <= LENGTH_PREFIX and \
                len_bytes(rest.encode(ENCODING)) <= LENGTH_NAME:
            return (prefix, rest)
        i += 1
    raise ValueError("name is too long")


class TarInfo:
    """Metadata for one tar member (the commonly used face of CPython TarInfo)."""

    name: str = ""
    mode: int = 0o644
    uid: int = 0
    gid: int = 0
    size: int = 0
    mtime: int = 0
    chksum: int = 0
    type: bytes = REGTYPE
    linkname: str = ""
    uname: str = ""
    gname: str = ""
    devmajor: int = 0
    devminor: int = 0
    offset: int = 0
    offset_data: int = 0

    def __init__(self, name: str = "") -> None:
        self.name = name
        self.mode = 0o644
        self.uid = 0
        self.gid = 0
        self.size = 0
        self.mtime = 0
        self.chksum = 0
        self.type = REGTYPE
        self.linkname = ""
        self.uname = ""
        self.gname = ""
        self.devmajor = 0
        self.devminor = 0
        self.offset = 0
        self.offset_data = 0

    # -- type predicates --
    def isfile(self) -> bool:
        return _is_regular_type(self.type)

    def isreg(self) -> bool:
        return _is_regular_type(self.type)

    def islnk(self) -> bool:
        return self.type == LNKTYPE

    def issym(self) -> bool:
        return self.type == SYMTYPE

    def isdir(self) -> bool:
        return self.type == DIRTYPE

    def isdev(self) -> bool:
        return self.type == CHRTYPE or self.type == BLKTYPE or self.type == FIFOTYPE

    def ischr(self) -> bool:
        return self.type == CHRTYPE

    def isblk(self) -> bool:
        return self.type == BLKTYPE

    def isfifo(self) -> bool:
        return self.type == FIFOTYPE

    def iscont(self) -> bool:
        return self.type == CONTTYPE

    def issparse(self) -> bool:
        return self.type == GNUTYPE_SPARSE

    # -- header parsing and generation --
    @classmethod
    def frombuf(cls, buf: bytes, encoding: str = "utf-8", errors: str = "replace") -> "TarInfo":
        """Parse a 512-byte header; a bad checksum raises InvalidHeaderError."""
        n: int = len_bytes(buf)
        if n == 0:
            raise EmptyHeaderError("empty header")
        if n != BLOCKSIZE:
            raise TruncatedHeaderError("truncated header")
        if buf == NUL * BLOCKSIZE:
            raise EOFHeaderError("end of file header")

        chksum: int = _nti(buf[148:156])
        sums: tuple[int, int] = _calc_chksums(buf)
        if chksum != sums[0] and chksum != sums[1]:
            raise InvalidHeaderError("bad checksum")

        obj = cls()
        obj.name = _nts(buf[0:100])
        obj.mode = _nti(buf[100:108])
        obj.uid = _nti(buf[108:116])
        obj.gid = _nti(buf[116:124])
        obj.size = _nti(buf[124:136])
        obj.mtime = _nti(buf[136:148])
        obj.chksum = chksum
        obj.type = buf[156:157]
        obj.linkname = _nts(buf[157:257])
        obj.uname = _nts(buf[265:297])
        obj.gname = _nts(buf[297:329])
        obj.devmajor = _nti(buf[329:337])
        obj.devminor = _nti(buf[337:345])
        prefix: str = _nts(buf[345:500])

        # Old V7 format marks a directory with a regular header plus a trailing '/'.
        if obj.type == AREGTYPE and obj.name.endswith("/"):
            obj.type = DIRTYPE
        if len_bytes(prefix) > 0:
            obj.name = prefix + "/" + obj.name
        if obj.isdir():
            obj.name = obj.name.rstrip("/")
        return obj

    def tobuf(self, format: int = 0, encoding: str = "utf-8", errors: str = "replace") -> bytes:
        """Serialize to a 512-byte ustar header; the format argument is ignored."""
        name: str = self.name
        # As in CPython get_info(): append a trailing '/' for directories (stripped
        # again on read).
        if self.type == DIRTYPE and not name.endswith("/"):
            name = name + "/"
        prefix: str = ""
        if len_bytes(name.encode(ENCODING)) > LENGTH_NAME:
            prefix, name = _posix_split_name(name)
        if len_bytes(self.linkname.encode(ENCODING)) > LENGTH_LINK:
            raise ValueError("linkname is too long")

        filetype: bytes = self.type
        devmajor: bytes = NUL * 8
        devminor: bytes = NUL * 8
        if filetype == CHRTYPE or filetype == BLKTYPE:
            devmajor = _itn(self.devmajor, 8)
            devminor = _itn(self.devminor, 8)

        parts: list[bytes] = []
        parts.append(_stn(name, 100))
        parts.append(_itn(self.mode & 0o7777, 8))
        parts.append(_itn(self.uid, 8))
        parts.append(_itn(self.gid, 8))
        parts.append(_itn(self.size, 12))
        parts.append(_itn(self.mtime, 12))
        parts.append(b"        ")  # chksum placeholder (8 spaces)
        parts.append(filetype[:1] if len_bytes(filetype) > 0 else REGTYPE)
        parts.append(_stn(self.linkname, 100))
        parts.append(POSIX_MAGIC)
        parts.append(_stn(self.uname, 32))
        parts.append(_stn(self.gname, 32))
        parts.append(devmajor)
        parts.append(devminor)
        parts.append(_stn(prefix, 155))
        body: bytes = b""
        for p in parts:
            body = body + p
        body = body + NUL * (BLOCKSIZE - len_bytes(body))
        chksum: int = _calc_chksums(body)[0]
        ck: bytes = _oct(chksum, 6).encode("ascii") + NUL
        return body[:148] + ck + body[155:]

    def get_info(self) -> dict[str, object]:
        """Return the attribute dict; directories get a trailing '/' (CPython get_info)."""
        info: dict[str, object] = {}
        info["name"] = self.name
        info["mode"] = self.mode & 0o7777
        info["uid"] = self.uid
        info["gid"] = self.gid
        info["size"] = self.size
        info["mtime"] = self.mtime
        info["chksum"] = self.chksum
        info["type"] = self.type
        info["linkname"] = self.linkname
        info["uname"] = self.uname
        info["gname"] = self.gname
        info["devmajor"] = self.devmajor
        info["devminor"] = self.devminor
        if self.type == DIRTYPE and not self.name.endswith("/"):
            info["name"] = self.name + "/"
        return info

    def __repr__(self) -> str:
        return "<TarInfo " + repr(self.name) + ">"

class TarFile:
    """Tar archive handle (whole-archive I/O; see the module docstring)."""

    name: str = ""
    mode: str = "r"
    format: int = PAX_FORMAT
    encoding: str = "utf-8"
    errors: str = "replace"
    debuglevel: int = 0
    dereference: bool = False
    ignore_zeros: bool = False
    errorlevel: int = 1
    closed: bool = False

    members: list[TarInfo]
    fileobj: file
    offset: int = 0

    _comp: str
    _data: bytes
    _wparts: list[bytes]
    _compresslevel: int
    _auto: bool = False
    _end: int = 0
    _pax_global: dict[str, str]

    def __init__(self, name: str = "", mode: str = "r", fileobj: file = None,
                 format: int = PAX_FORMAT, encoding: str = "utf-8",
                 errors: str = "replace", compresslevel: int = 9,
                 ignore_zeros: bool = False) -> None:
        self.name = name
        self.format = format
        self.encoding = encoding
        self.errors = errors
        self.debuglevel = 0
        self.dereference = False
        # Whole-archive I/O: parsing already happens in __init__, so ignore_zeros
        # must be passed to the constructor (open(..., ignore_zeros=True)); a later
        # assignment has no effect.
        self.ignore_zeros = ignore_zeros
        self.errorlevel = 1
        self.closed = False
        self.members = []
        self.fileobj = fileobj
        self.offset = 0
        self._data = b""
        self._wparts = []
        self._pax_global = {}
        self._compresslevel = compresslevel

        filemode: str = mode
        comp: str = ""
        if ":" in mode:
            parts: list[str] = mode.split(":", 1)
            filemode = parts[0]
            comp = parts[1]
            if len(filemode) == 0:
                filemode = "r"
            if len(comp) == 0:
                comp = "tar"
        elif "|" in mode:
            # Stream modes are handled as whole-archive I/O (a documented boundary).
            parts = mode.split("|", 1)
            filemode = parts[0]
            if len(filemode) == 0:
                filemode = "r"
            comp = "tar"
        if len(comp) == 0:
            comp = "tar"
        self._comp = comp
        self.mode = filemode

        if filemode != "r" and filemode != "w" and filemode != "x" and filemode != "a":
            raise ValueError("mode must be 'r', 'a', 'w' or 'x'")
        if filemode != "r" and (comp == "gz" or comp == "*"):
            pass
        if filemode == "a" and (comp == "gz" or comp == "bz2"):
            raise CompressionError("'a' mode is not allowed for compressed archives")

        # "r"/"r:*" auto-sniff as in CPython: a bad first header becomes ReadError.
        self._auto = mode == "r" or mode == "r:*"
        if filemode == "r":
            self._read_all(comp)
            self._parse()
        elif filemode == "a":
            raw: bytes = self._read_raw()
            self._data = raw
            if len_bytes(raw) > 0:
                self._parse()
                self._wparts.append(raw[0:self._end])
                self.offset = self._end
        elif filemode == "x":
            if len(name) > 0 and _osp.exists(name):
                raise FileExistsError("File exists: " + repr(name))

    # -- reading: fetch bytes, decompress, parse --
    def _read_raw(self) -> bytes:
        if self.fileobj is not None:
            return cast(bytes, self.fileobj.read())
        if len(self.name) > 0:
            if not _osp.exists(self.name):
                return b""
            return _gzipio.read_bin(self.name)
        raise ValueError("nothing to open")

    def _read_all(self, comp: str) -> None:
        like: bytes = self._read_raw()
        if len_bytes(like) == 0 and len(self.name) > 0 and self.fileobj is None:
            raise FileNotFoundError("No such file: " + repr(self.name))
        self._data = self._decompress(like, comp)

    def _decompress(self, raw: bytes, comp: str) -> bytes:
        if comp == "*":
            if len_bytes(raw) >= 2 and raw[0] == 0x1F and raw[1] == 0x8B:
                comp = "gz"
            else:
                comp = "tar"
        if comp == "gz":
            try:
                return _gzip.decompress(raw)
            except OSError as e:
                raise ReadError("not a gzip file")
            except EOFError as e:
                raise ReadError("not a gzip file")
        if comp == "tar" or len(comp) == 0:
            return raw
        raise CompressionError("unknown compression type " + repr(comp))

    def _parse(self) -> None:
        data: bytes = self._data
        total: int = len_bytes(data)
        pos: int = 0
        first: bool = True
        self._end = 0
        while pos + BLOCKSIZE <= total:
            buf: bytes = data[pos:pos + BLOCKSIZE]
            if buf == NUL * BLOCKSIZE:
                if self.ignore_zeros:
                    # As CPython ignore_zeros: skip zero blocks and keep looking for
                    # the next header (the "skip garbage blocks" half is not done).
                    pos += BLOCKSIZE
                    continue
                self._end = pos
                return
            ti: TarInfo = self._header_at(data, pos, first)
            first = False
            ti.offset = pos
            pos += BLOCKSIZE
            if len(self._pax_global) > 0:
                _apply_pax(ti, self._pax_global)
            ti = self._proc_header(ti, pos)
            # _proc_header returns the real member header; data follows its own header.
            hdr_end: int = ti.offset + BLOCKSIZE
            ti.offset_data = hdr_end
            if ti.isreg() or not _is_supported_type(ti.type):
                end: int = hdr_end + _roundup(ti.size, BLOCKSIZE)
                if end > total:
                    raise ReadError("unexpected end of data")
                pos = end
            else:
                pos = hdr_end
            self.members.append(ti)
        self._end = pos
        if pos < total:
            # Fewer than one block left: only an all-zero tail is a normal end.
            rest: bytes = data[pos:total]
            k: int = 0
            while k < len_bytes(rest) and rest[k] == 0:
                k += 1
            if k < len_bytes(rest):
                raise ReadError("unexpected end of data")

    def _header_at(self, data: bytes, pos: int, first: bool) -> TarInfo:
        """Read one header block; a bad first header becomes ReadError when auto-sniffing."""
        buf: bytes = data[pos:pos + BLOCKSIZE]
        if first:
            try:
                return TarInfo.frombuf(buf, self.encoding, self.errors)
            except HeaderError as e:
                if self._auto:
                    raise ReadError("file could not be opened successfully: " + str(e))
                raise
        return TarInfo.frombuf(buf, self.encoding, self.errors)

    def _next_header(self, pos: int) -> TarInfo:
        data: bytes = self._data
        total: int = len_bytes(data)
        if pos + BLOCKSIZE > total:
            raise ReadError("unexpected end of data")
        buf: bytes = data[pos:pos + BLOCKSIZE]
        if buf == NUL * BLOCKSIZE:
            raise ReadError("unexpected end of data")
        nxt: TarInfo = TarInfo.frombuf(buf, self.encoding, self.errors)
        nxt.offset = pos
        return nxt

    def _proc_header(self, ti: TarInfo, data_pos: int) -> TarInfo:
        """Consume GNU long name/link and pax extension headers, return the real one.

        GNU writes K (long linkname), then L (long name), then the real header, and
        pax x headers stack the same way, so pending fields are accumulated in a
        loop instead of being overridden layer by layer.
        """
        data: bytes = self._data
        total: int = len_bytes(data)
        cur: TarInfo = ti
        cur_pos: int = data_pos
        pend_name: str = ""
        pend_link: str = ""
        pend_pax: dict[str, str] = {}
        while True:
            ty: bytes = cur.type
            if ty == GNUTYPE_LONGNAME or ty == GNUTYPE_LONGLINK:
                if cur_pos + cur.size > total:
                    raise ReadError("unexpected end of data")
                g_payload: bytes = data[cur_pos:cur_pos + cur.size]
                g_pos: int = cur_pos + _roundup(cur.size, BLOCKSIZE)
                g_nxt: TarInfo = self._next_header(g_pos)
                if ty == GNUTYPE_LONGNAME:
                    pend_name = _nts(g_payload)
                else:
                    pend_link = _nts(g_payload)
                cur = g_nxt
                cur_pos = g_pos + BLOCKSIZE
                continue
            if ty == XHDTYPE or ty == XGLTYPE:
                if cur_pos + cur.size > total:
                    raise ReadError("unexpected end of data")
                x_payload: bytes = data[cur_pos:cur_pos + cur.size]
                x_pos: int = cur_pos + _roundup(cur.size, BLOCKSIZE)
                hdrs: dict[str, str] = _parse_pax(x_payload)
                if ty == XGLTYPE:
                    for k in hdrs:
                        self._pax_global[k] = hdrs[k]
                else:
                    for k in hdrs:
                        pend_pax[k] = hdrs[k]
                cur = self._next_header(x_pos)
                cur_pos = x_pos + BLOCKSIZE
                continue
            return _finish_header(cur, pend_name, pend_link, pend_pax)

    # -- public read API --
    def _check(self, allow: str) -> None:
        # CPython 3.14 raises OSError (not ValueError) when closed or mode-mismatched.
        if self.closed:
            raise OSError("TarFile is closed")
        if len(allow) > 0 and not (self.mode in allow):
            raise OSError("bad operation for mode " + repr(self.mode))

    def _find_index(self, nm: str) -> int:
        i: int = len(self.members) - 1
        while i >= 0:
            if self.members[i].name == nm:
                return i
            i -= 1
        return -1

    def getmembers(self) -> list[TarInfo]:
        self._check("")
        return self.members

    def getnames(self) -> list[str]:
        out: list[str] = []
        for m in self.getmembers():
            out.append(m.name)
        return out

    def getmember(self, name: str) -> TarInfo:
        i: int = self._find_index(name.rstrip("/"))
        if i < 0:
            raise KeyError("filename " + repr(name) + " not found")
        return self.members[i]

    def extractfile(self, member: object) -> BytesIO:
        """Return a BytesIO view for data members, or an empty BytesIO otherwise.

        Directories and devices yield an empty BytesIO where CPython returns None;
        see the boundary notes in the module docstring.
        """
        self._check("r")
        if isinstance(member, TarInfo):
            ti: TarInfo = cast(TarInfo, member)
        else:
            ti = self.getmember(cast(str, member))
        return self._extractfile_ti(ti)

    def _extractfile_ti(self, ti: TarInfo) -> BytesIO:
        if ti.isreg() or not _is_supported_type(ti.type):
            start: int = ti.offset_data
            end: int = start + ti.size
            if end > len_bytes(self._data):
                raise ReadError("unexpected end of data")
            return BytesIO(self._data[start:end])
        if ti.islnk() or ti.issym():
            tgt: TarInfo = self._find_link_target(ti)
            return self._extractfile_ti(tgt)
        return BytesIO(b"")

    def _find_link_target(self, ti: TarInfo) -> TarInfo:
        nm: str = ti.name
        depth: int = 0
        cur: TarInfo = ti
        while cur.islnk() or cur.issym():
            nm = cur.linkname
            depth += 1
            if depth > 32:
                raise ExtractError("link cycle detected")
            cur = self.getmember(nm)
        return cur

    def __iter__(self) -> list[TarInfo]:
        return self.getmembers()

    # -- write API --
    def _write_member(self, tarinfo: TarInfo, data: bytes) -> None:
        """Write one member: header plus data (data is exactly tarinfo.size bytes)."""
        buf: bytes = tarinfo.tobuf(self.format, self.encoding, self.errors)
        self._wparts.append(buf)
        self.offset += len_bytes(buf)
        if tarinfo.size > 0:
            if len_bytes(data) != tarinfo.size:
                raise ReadError("unexpected end of data")
            self._wparts.append(data)
            rem: int = tarinfo.size % BLOCKSIZE
            if rem > 0:
                self._wparts.append(NUL * (BLOCKSIZE - rem))
            self.offset += _roundup(tarinfo.size, BLOCKSIZE)
        self.members.append(tarinfo)

    def addfile(self, tarinfo: TarInfo, fileobj: file = None) -> None:
        """Write a member; a non-empty regular file requires fileobj (size bytes read).

        Writing goes through the byte-level _write_member so this module also
        compiles with language gating off (no BytesIO is passed as a `file`).
        """
        self._check("awx")
        if fileobj is None:
            if tarinfo.isreg() and tarinfo.size != 0:
                raise ValueError("fileobj not provided for non zero-size regular file")
            self._write_member(tarinfo, b"")
            return
        chunk: bytes = cast(bytes, fileobj.read(tarinfo.size))
        self._write_member(tarinfo, chunk)

    def addfile_bytes(self, tarinfo: TarInfo, data: bytes) -> None:
        """Convenience entry point taking the bytes directly (CPython uses fileobj)."""
        self._check("awx")
        self._write_member(tarinfo, data)

    def gettarinfo(self, name: str = "", arcname: str = "") -> TarInfo:
        """Build a TarInfo from lstat (uid/gid 0, no uname/gname; see the docs)."""
        self._check("awx")
        an: str = arcname
        if len(an) == 0:
            an = name
        an = an.replace(os.sep, "/")
        while an.startswith("/"):
            an = an[1:]
        st: list[int] = _stat_path(name, self.dereference)
        stmd: int = st[0]
        kind: int = st[6]
        typeflag: bytes = REGTYPE
        linkname: str = ""
        if (kind & 4) != 0 and not self.dereference:
            typeflag = SYMTYPE
            linkname = _readlink_path(name)
        elif (kind & 2) != 0:
            typeflag = DIRTYPE
        elif (kind & 1) != 0:
            typeflag = REGTYPE
        else:
            raise ValueError("unsupported file type: " + repr(name))
        ti: TarInfo = TarInfo()
        ti.name = an
        ti.mode = stmd
        ti.uid = 0
        ti.gid = 0
        if typeflag == REGTYPE:
            ti.size = st[5]
        else:
            ti.size = 0
        ti.mtime = st[1]
        ti.type = typeflag
        ti.linkname = linkname
        return ti

    def add(self, name: str, arcname: str = "", recursive: bool = True) -> None:
        """Add a file or directory from disk, recursing into directories."""
        self._check("awx")
        an: str = arcname
        if len(an) == 0:
            an = name
        if len(self.name) > 0 and _osp.abspath(name) == _osp.abspath(self.name):
            return
        ti: TarInfo = self.gettarinfo(name, an)
        if ti.isreg():
            data: bytes = _gzipio.read_bin(name)
            self._write_member(ti, data)
        elif ti.isdir():
            self.addfile(ti)
            if recursive:
                entries: list[str] = sorted(os.listdir(name))
                for e in entries:
                    self.add(_osp.join(name, e), _osp.join(an, e), recursive)
        else:
            self.addfile(ti)

    # -- extraction to disk --
    def _resolve_member(self, member: object) -> TarInfo:
        if isinstance(member, TarInfo):
            return cast(TarInfo, member)
        return self.getmember(cast(str, member))

    def extract(self, member: object, path: str = "", set_attrs: bool = True) -> None:
        self._check("r")
        ti: TarInfo = self._resolve_member(member)
        base: str = path
        if len(base) == 0:
            base = "."
        rel: str = _safe_name(ti.name)
        target: str = _osp.join(base, rel)
        _validate_extract_member(base, rel, ti)
        self._extract_member(ti, target, set_attrs)

    def extractall(self, path: str = ".", members: object = None) -> None:
        self._check("r")
        dirs: list[TarInfo] = []
        base: str = path
        if len(base) == 0:
            base = "."
        chosen: list[TarInfo] = []
        if members is None:
            chosen = self.members
        else:
            ms: list[object] = list(members)
            for m in ms:
                chosen.append(self._resolve_member(m))
        for ti in chosen:
            rel: str = _safe_name(ti.name)
            target: str = _osp.join(base, rel)
            _validate_extract_member(base, rel, ti)
            if ti.isdir():
                # Directory attributes come last: extracting children resets mtime.
                dirs.append(ti)
                self._extract_member(ti, target, False)
            else:
                self._extract_member(ti, target, True)
        i: int = len(dirs) - 1
        while i >= 0:
            d: TarInfo = dirs[i]
            dp: str = _osp.join(base, _safe_name(d.name))
            if not _path_is_link(dp) and _osp.isdir(dp):
                self._chmod(d, dp)
                self._utime(d, dp)
            i -= 1

    def _extract_member(self, ti: TarInfo, targetpath: str, set_attrs: bool) -> None:
        tp: str = targetpath.rstrip("/")
        tp = tp.replace("/", os.sep)
        upper: str = _osp.dirname(tp)
        if len(upper) > 0 and not _osp.exists(upper):
            os.makedirs(upper, exist_ok=True)
        if ti.isreg() or not _is_supported_type(ti.type):
            self._makefile(ti, tp)
        elif ti.isdir():
            self._makedir(ti, tp)
        elif ti.issym() or ti.islnk():
            self._makelink(ti, tp)
        else:
            self._makefile(ti, tp)
        if set_attrs:
            if not ti.issym():
                self._chmod(ti, tp)
                self._utime(ti, tp)

    def _makefile(self, ti: TarInfo, targetpath: str) -> None:
        start: int = ti.offset_data
        end: int = start + ti.size
        if end > len_bytes(self._data):
            raise ReadError("unexpected end of data")
        _gzipio.write_bin(targetpath, self._data[start:end])

    def _makedir(self, ti: TarInfo, targetpath: str) -> None:
        try:
            os.mkdir(targetpath)
        except FileExistsError:
            if not _osp.isdir(targetpath):
                raise

    def _makelink(self, ti: TarInfo, targetpath: str) -> None:
        if ti.issym():
            if _osp.islink(targetpath) or _osp.exists(targetpath):
                os.unlink(targetpath)
            rc: int = _sc.symlink(ti.linkname, targetpath)
            if rc != 0:
                _os_error("symlink", rc, targetpath)
            return
        # Hard links (LNKTYPE): there is no os.link, so follow the CPython fallback
        # of copying the target content and storing a plain file.
        tgt: TarInfo = self._find_link_target(ti)
        if _osp.islink(targetpath) or _osp.exists(targetpath):
            os.unlink(targetpath)
        self._makefile(tgt, targetpath)

    def _chmod(self, ti: TarInfo, targetpath: str) -> None:
        os.chmod(targetpath, ti.mode & 0o7777)

    def _utime(self, ti: TarInfo, targetpath: str) -> None:
        rc: int = _sc.utime(targetpath, ti.mtime, 0, ti.mtime, 0, 1)
        if rc != 0:
            _os_error("utime", rc, targetpath)

    # -- finalization --
    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.mode == "r":
            return
        self._wparts.append(NUL * (BLOCKSIZE * 2))
        self.offset += BLOCKSIZE * 2
        rem: int = self.offset % RECORDSIZE
        if rem > 0:
            self._wparts.append(NUL * (RECORDSIZE - rem))
        payload: bytes = b""
        for p in self._wparts:
            payload = payload + p
        if self._comp == "gz":
            try:
                payload = _gzip.compress(payload, self._compresslevel)
            except OSError as e:
                raise CompressionError("gzip compression failed")
        if self.fileobj is not None:
            self.fileobj.write(cast(str, payload))
            self.fileobj.flush()
        elif len(self.name) > 0:
            _gzipio.write_bin(self.name, payload)

    def __enter__(self) -> "TarFile":
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> bool:
        self.close()
        return False


def _parse_pax(payload: bytes) -> dict[str, str]:
    """Parse a pax extension header ("<len> key=value\n" records) into a dict."""
    hdrs: dict[str, str] = {}
    blob: str = payload.decode("utf-8", "replace")
    while len(blob) > 0:
        sp: int = blob.find(" ")
        if sp <= 0:
            break
        rec_len: int = 0
        try:
            rec_len = int(blob[:sp])
        except ValueError:
            break
        if rec_len <= 0 or rec_len > len(blob):
            break
        rec: str = blob[sp + 1:rec_len - 1]
        eq: int = rec.find("=")
        if eq > 0:
            hdrs[rec[:eq]] = rec[eq + 1:]
        blob = blob[rec_len:]
    return hdrs


def _finish_header(h: TarInfo, nm: str, ln: str, pax: dict[str, str]) -> TarInfo:
    """Apply accumulated long name/link/pax fields to the real header (pax wins)."""
    if len(nm) > 0:
        h.name = nm
    if len(ln) > 0:
        h.linkname = ln
    if len(pax) > 0:
        _apply_pax(h, pax)
    return h


def _apply_pax(ti: TarInfo, hdrs: dict[str, str]) -> None:
    if "path" in hdrs:
        ti.name = hdrs["path"]
    if "linkpath" in hdrs:
        ti.linkname = hdrs["linkpath"]
    if "size" in hdrs:
        try:
            ti.size = int(hdrs["size"])
        except ValueError:
            pass
    if "mtime" in hdrs:
        try:
            ti.mtime = int(float(hdrs["mtime"]))
        except ValueError:
            pass
    if "uid" in hdrs:
        try:
            ti.uid = int(hdrs["uid"])
        except ValueError:
            pass
    if "gid" in hdrs:
        try:
            ti.gid = int(hdrs["gid"])
        except ValueError:
            pass
    if "uname" in hdrs:
        ti.uname = hdrs["uname"]
    if "gname" in hdrs:
        ti.gname = hdrs["gname"]


def is_tarfile(name: str) -> bool:
    try:
        data: bytes = _gzipio.read_bin(name)
    except OSError:
        return False
    if len_bytes(data) >= 2 and data[0] == 0x1F and data[1] == 0x8B:
        try:
            data = _gzip.decompress(data)
        except OSError:
            return False
        except EOFError:
            return False
    if len_bytes(data) < BLOCKSIZE:
        return False
    try:
        TarInfo.frombuf(data[0:BLOCKSIZE])
        return True
    except TarError:
        return False


def open(name: str = "", mode: str = "r", fileobj: file = None,
         format: int = PAX_FORMAT, encoding: str = "utf-8",
         errors: str = "replace", compresslevel: int = 9,
         ignore_zeros: bool = False) -> "TarFile":
    """Open a tar archive (r/w/x/a with an optional :gz; fileobj or path, not both)."""
    if len(name) == 0 and fileobj is None:
        raise ValueError("nothing to open")
    return TarFile(name, mode, fileobj, format, encoding, errors, compresslevel,
                   ignore_zeros)

# -- filesystem helpers (_shutilc glue: stat/readlink/symlink/utime) --
def _os_error(what: str, rc: int, path: str) -> object:
    msg: str = what + ": " + _sc.strerror(rc) + ": " + repr(path)
    if rc == -1:
        raise FileNotFoundError(msg)
    if rc == -2:
        raise FileExistsError(msg)
    if rc == -3:
        raise PermissionError(msg)
    if rc == -4:
        raise NotADirectoryError(msg)
    if rc == -5:
        raise IsADirectoryError(msg)
    raise OSError(msg)


def _stat_path(path: str, follow: bool) -> list[int]:
    """Return lstat/stat as [mode, mtime_s, mtime_ns, atime_s, atime_ns, size, kind]."""
    out: list[int] = [0, 0, 0, 0, 0, 0, 0]
    f: int = 0
    if follow:
        f = 1
    rc: int = _sc.stat(path, f, out)
    if rc != 0:
        _os_error("stat", rc, path)
    return out


def _readlink_path(path: str) -> str:
    cap: int = 4096
    while True:
        buf: bytes = bytes(cap)
        n: int = _sc.readlink(path, buf, cap)
        if n >= 0:
            return buf[:n].decode("utf-8", "replace")
        if n == -1 and cap < 1048576:
            cap = cap * 2
            continue
        _os_error("readlink", n, path)
        return ""


def _safe_name(name: str) -> str:
    """Sanitize a member name: strip leading separators/drives and drop special components."""
    parts: list[str] = []
    raw: list[str] = name.replace("\\", "/").split("/")
    i: int = 0
    while i < len(raw):
        p: str = raw[i]
        if len(p) > 0 and p != "." and p != "..":
            # Strip a Windows drive prefix from the first kept component ("C:evil" -> "evil");
            # on POSIX "C:" is a valid filename prefix.
            if os.name == "nt" and len(parts) == 0 and len(p) >= 2 and p[1] == ":":
                o: int = ord(p[0])
                if (o >= 65 and o <= 90) or (o >= 97 and o <= 122):
                    p = p[2:]
            if len(p) > 0 and p != "." and p != "..":
                parts.append(p)
        i += 1
    return "/".join(parts)


def _path_is_link(path: str) -> bool:
    try:
        st: list[int] = _stat_path(path, False)
        return (st[6] & 4) != 0
    except OSError:
        return False


def _validate_extract_member(base: str, rel: str, ti: TarInfo) -> None:
    # Refuse existing symlink ancestors and (for regular members) a symlink at the target.
    parts: list[str] = rel.split("/")
    if len(rel) == 0:
        parts = []
    cur: str = base
    i: int = 0
    while i + 1 < len(parts):
        cur = _osp.join(cur, parts[i])
        if _path_is_link(cur):
            raise ExtractError("refusing to extract through symlink: " + parts[i])
        i += 1
    if len(parts) == 0:
        if ti.issym() or ti.islnk():
            raise ExtractError("refusing to create a link at the extraction root")
        return
    final: str = _osp.join(cur, parts[len(parts) - 1])
    if not ti.issym() and not ti.islnk() and _path_is_link(final):
        raise ExtractError("refusing to extract over symlink: " + parts[len(parts) - 1])
    if ti.issym() and not _linkname_within(rel, ti.linkname):
        raise ExtractError("symlink target escapes extraction root: " + ti.name)


def _linkname_within(rel: str, linkname: str) -> bool:
    # Relative symlink target must not resolve above the extraction root.
    ln: str = linkname.replace("\\", "/")
    if len(ln) == 0 or ln[0] == "/":
        return False
    if os.name == "nt" and len(ln) >= 2 and ln[1] == ":":
        return False
    parts: list[str] = rel.split("/")
    stack: list[str] = []
    i: int = 0
    while i + 1 < len(parts):
        if len(parts[i]) > 0:
            stack.append(parts[i])
        i += 1
    segs: list[str] = ln.split("/")
    j: int = 0
    while j < len(segs):
        s: str = segs[j]
        if s == "..":
            if len(stack) == 0:
                return False
            stack.pop()
        elif len(s) > 0 and s != ".":
            stack.append(s)
        j += 1
    return True
