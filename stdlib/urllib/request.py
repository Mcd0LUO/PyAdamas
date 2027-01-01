"""HTTP client built on libcurl.

The high-level API mirrors the everyday surface of CPython urllib.request:
urlopen(url, data=None, timeout=..., headers=..., method=...) returns a Response
with .status/.code/.read()/.headers/.geturl()/.getcode()/.info() and
context-manager support. GET/POST, custom headers, timeouts, redirects and HTTPS
(the system libcurl provides TLS with certificate verification on by default).
The hot path goes through `cimport _curlc`, linking curl plus the C glue in
stdlib/curl_glue.c: the CURL handle, callbacks and buffer growth all stay on the
C side, and Python only passes strings and out-parameter arrays.

Documented boundaries:
- Whole-body transfer: the response body is buffered in memory at once (the same
  approach as GzipFile).
- urlopen's signature is a subset: headers/method are direct keyword arguments
  (CPython requires a Request object); the Request/OpenerDirector/handler
  machinery is not implemented.
- data accepts bytes (a str is passed through as utf-8, whereas CPython requires
  bytes); with data the default method is POST and a
  Content-Type: application/x-www-form-urlencoded header is added (as CPython).
- timeout is a whole-request timeout (CURLOPT_TIMEOUT_MS), while CPython applies
  it per socket operation; omitting it or passing a negative value means no
  timeout. A timeout raises URLError with reason="timed out".
- Redirects are followed (MAXREDIRS=10); the 301/302/303 POST-to-GET switch and
  the method-preserving 307/308 follow libcurl's defaults.
- The default User-Agent is libcurl/x.y (CPython sends Python-urllib/3.x) and can
  be overridden through headers. Accept-Encoding does not request compression
  (identity, as in CPython).
- HTTP status >= 400 raises HTTPError (a URLError subclass carrying
  .code/.status/.headers/.read() on the response part); a network failure raises
  URLError (an OSError subclass with .reason).
- Only http/https are supported; any other scheme raises URLError (unknown url
  type).
- Header names/values and the request method are validated before reaching
  libcurl: CR/LF (and ':' in header names, whitespace in methods) raise
  ValueError. urlretrieve creates its temporary file with mkstemp/fdopen.
- Long-tail pieces such as urllib.parse integration and OpenerDirector handlers
  are not implemented.
"""

cimport _curlc as _c
from urllib.error import URLError, HTTPError, HTTPMessage
import os
import tempfile
from typing import cast


_ERRCAP: int = 256
_EFFCAP: int = 2048


def _trim_decode(buf: bytes, n: int) -> str:
    return buf[:n].decode("utf-8", "replace")


def _perform(url: str, method: str, body: bytes, blen: int, hstr: str, ms: int,
             out: list[int], err: bytes, eff: bytes) -> int:
    # A small standalone frame with fully typed parameters: a 12-argument cimport
    # call issued from a complex frame hits the baseline ptr fill bug (a bytes
    # local reassigned from unknown is passed as object+8; see the known-issues
    # notes from the historical stdlib batch2 record for the minimal repro).
    return _c.request(url, method, body, blen, hstr, ms, 1, out, err, _ERRCAP, eff, _EFFCAP)


def _reason_of(raw: str) -> str:
    blocks = raw.split("\r\n\r\n")
    last = ""
    for b in blocks:
        if len(b.strip()) > 0:
            last = b
    lines = last.split("\r\n")
    if len(lines) == 0:
        return ""
    parts = lines[0].split(" ", 2)
    if len(parts) >= 3:
        return parts[2]
    return ""


class Response:
    """Response object returned by urlopen (whole-body buffering; see the module docstring)."""
    status: int
    code: int
    url: str
    headers: HTTPMessage
    closed: bool
    _buf: bytes
    _pos: int

    def __init__(self, url: str, status: int, headers: HTTPMessage, body: bytes) -> None:
        self.url = url
        self.status = status
        self.code = status
        self.headers = headers
        self.closed = False
        self._buf = body
        self._pos = 0

    def read(self, size: int = -1) -> bytes:
        if self.closed:
            raise ValueError("I/O operation on closed file")
        n = len(self._buf)
        end = n
        if size >= 0 and self._pos + size < n:
            end = self._pos + size
        chunk = self._buf[self._pos:end]
        self._pos = end
        return chunk

    def readline(self, size: int = -1) -> bytes:
        if self.closed:
            raise ValueError("I/O operation on closed file")
        n = len(self._buf)
        if self._pos >= n:
            return b""
        nl = self._buf.find(b"\n", self._pos)
        end = n
        if nl >= 0:
            end = nl + 1
        if size >= 0 and self._pos + size < end:
            end = self._pos + size
        chunk = self._buf[self._pos:end]
        self._pos = end
        return chunk

    def readlines(self) -> list[bytes]:
        out: list[bytes] = []
        while True:
            line = self.readline()
            if len(line) == 0:
                break
            out.append(line)
        return out

    def close(self) -> None:
        self.closed = True

    def geturl(self) -> str:
        return self.url

    def getcode(self) -> int:
        return self.status

    def info(self) -> HTTPMessage:
        return self.headers

    def __iter__(self) -> list[bytes]:
        return self.readlines()

    def __enter__(self) -> "Response":
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> bool:
        self.close()
        return False


class Request:
    """Request object (the everyday surface of CPython urllib.request.Request).

    Holds url/data/headers/method; headers takes dict[str, str] and keys are
    capitalised the way CPython's add_header does. get_method() derives the method
    from method > data (POST) > GET; provides add_header/has_header/get_header/
    remove_header/header_items and get_full_url/host/selector/type. Long-tail
    attributes such as unredirected_hdrs are not implemented.
    """
    full_url: str
    data: object
    headers: dict[str, str]
    method: object
    type: str
    host: str
    selector: str

    def __init__(self, url: str, data: object = None, headers: object = None, *,
                 method: object = None) -> None:
        self.full_url = url
        self.data = data
        self.headers = {}
        if not (headers is None):
            hd: dict[str, str] = headers
            for k in hd:
                self.add_header(k, hd[k])
        self.method = method
        self.type = ""
        self.host = ""
        self.selector = ""
        pos = url.find("://")
        if pos > 0:
            self.type = url[:pos].lower()
            rest = url[pos + 3:]
            slash = rest.find("/")
            q = rest.find("?")
            cut = -1
            if slash >= 0:
                cut = slash
            if q >= 0 and (cut < 0 or q < cut):
                cut = q
            if cut < 0:
                self.host = rest
                self.selector = ""
            else:
                self.host = rest[:cut]
                if rest[cut] == "?":
                    self.selector = "/" + rest[cut:]
                else:
                    self.selector = rest[cut:]
        else:
            self.selector = url

    def get_method(self) -> object:
        if not (self.method is None):
            return self.method
        if not (self.data is None):
            return "POST"
        return "GET"

    def get_full_url(self) -> str:
        return self.full_url

    def add_header(self, key: str, val: str) -> None:
        if key.find("\r") >= 0 or key.find("\n") >= 0 or key.find(":") >= 0:
            raise ValueError("invalid header name")
        if val.find("\r") >= 0 or val.find("\n") >= 0:
            raise ValueError("invalid header value")
        self.headers[key.capitalize()] = val

    def has_header(self, header_name: str) -> bool:
        return header_name in self.headers

    def get_header(self, header_name: str, default: object = None) -> object:
        if header_name in self.headers:
            return self.headers[header_name]
        return default

    def remove_header(self, header_name: str) -> None:
        if header_name in self.headers:
            del self.headers[header_name]

    def header_items(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for k in self.headers:
            out.append((k, self.headers[k]))
        return out


def urlopen(url: object, data: object = None, timeout: float = -1.0, *,
            headers: object = None, method: object = None) -> Response:
    u: str = ""
    req_data: object = data
    req_headers: object = headers
    req_method: object = method
    if isinstance(url, Request):
        rq: Request = url
        u = rq.full_url
        if data is None:
            req_data = rq.data
        if headers is None:
            req_headers = rq.headers
        if method is None:
            req_method = rq.method
    else:
        u = url
    pos = u.find("://")
    if pos <= 0:
        raise ValueError("unknown url type: '" + u + "'")
    scheme = u[:pos].lower()
    if scheme != "http" and scheme != "https":
        raise URLError("unknown url type: " + scheme)
    m = ""
    if not (req_method is None):
        m = req_method
    body = b""
    blen = -1
    if not (req_data is None):
        body = req_data
        blen = len_bytes(body)
        if len(m) == 0:
            m = "POST"
    hd: dict[str, str] = {}
    if not (req_headers is None):
        hd = req_headers
    lines: list[str] = []
    has_ct = False
    for k in hd:
        if k.find("\r") >= 0 or k.find("\n") >= 0 or k.find(":") >= 0:
            raise ValueError("invalid header name")
        if hd[k].find("\r") >= 0 or hd[k].find("\n") >= 0:
            raise ValueError("invalid header value")
        lines.append(k + ": " + hd[k])
        if k.lower() == "content-type":
            has_ct = True
    mi_scan: int = 0
    while mi_scan < len(m):
        mc: str = m[mi_scan]
        if mc == "\r" or mc == "\n" or mc == " " or mc == "\t":
            raise ValueError("invalid method")
        mi_scan += 1
    if blen >= 0 and not has_ct:
        lines.append("Content-Type: application/x-www-form-urlencoded")
    hstr = "\n".join(lines)
    ms = 0
    if timeout > 0:
        ms = int(timeout * 1000)
    out: list[int] = [0, 0, 0, 0, 0, 0, 0, 0, 0]
    err = bytes(_ERRCAP)
    eff = bytes(_EFFCAP)
    rc = _perform(u, m, body, blen, hstr, ms, out, err, eff)
    if rc != 0:
        if rc == _c.CURLE_OPERATION_TIMEDOUT:
            # A timeout after the connection is established is a transfer-phase
            # timeout (CPython raises a bare TimeoutError); a connect-phase timeout
            # is wrapped in URLError. Connect time tells them apart.
            if out[8] > 0:
                raise TimeoutError("timed out")
            raise URLError("timed out")
        if rc == _c.CURLE_TOO_MANY_REDIRECTS:
            raise URLError("too many redirects")
        raise URLError(_trim_decode(err, out[6]))
    n = out[2]
    buf = bytes(n)
    _c.copy(buf, out[3], n)
    _c.free(out[3])
    hn = out[4]
    hbuf = bytes(hn)
    _c.copy(hbuf, out[5], hn)
    _c.free(out[5])
    hraw = hbuf.decode("utf-8", "replace")
    msg = HTTPMessage(hraw)
    status = out[1]
    final_url = _trim_decode(eff, out[7])
    if status >= 400:
        raise HTTPError(final_url, status, _reason_of(hraw), msg, buf)
    return Response(final_url, status, msg, buf)


def urlretrieve(url: object, filename: object = None,
                reporthook: object = None,
                data: object = None) -> tuple[str, HTTPMessage]:
    """Download the URL content into a file (a temporary file when filename is omitted) and return (path, headers)."""
    resp: Response = urlopen(url, data)
    body: bytes = resp.read()
    target: str = ""
    if isinstance(filename, str):
        target = filename
        outf = open(target, "wb")
        try:
            outf.write(cast(str, body))
        finally:
            outf.close()
    else:
        fd, target = tempfile.mkstemp(prefix="urllib-")
        outf = os.fdopen(fd, "wb")
        wrote: bool = False
        try:
            outf.write(cast(str, body))
            wrote = True
        finally:
            outf.close()
            if not wrote:
                try:
                    os.remove(target)
                except OSError:
                    pass
    if not (reporthook is None):
        reporthook(0, 1, len(body))
    return (target, resp.headers)


def urlcleanup() -> None:
    """CPython urlcleanup compatibility (nothing is cached here, so this is a no-op)."""
    return
