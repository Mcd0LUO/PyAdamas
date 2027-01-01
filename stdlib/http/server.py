"""Synchronous HTTP/1.1 server built on PyAdamas's native `net` module.

Provides HTTPServer, BaseHTTPRequestHandler and SimpleHTTPRequestHandler.
No extra C glue is linked; cooperates with PyAdamas vthreads via
`net.wait_readable`.

Semantic boundaries:
- Single-threaded synchronous loop (no OS thread pool; `serve_forever` polls
  with `net.wait_readable` so `shutdown()` from another vthread stops cleanly).
- Method dispatch uses explicit checks (`do_GET`, `do_HEAD`, `do_POST`,
  `do_PUT`, `do_DELETE`, `do_OPTIONS`, `do_PATCH`) because dynamic `getattr`
  does not resolve methods in PyAdamas; other verbs return 501.
- `SimpleHTTPRequestHandler` rejects path traversal (`..`, backslashes, drive
  prefixes, NUL bytes) and serves files strictly inside its root directory.
- `HTTPServer` accepts a handler factory callable `(fd, client_address, server)`
  (e.g. `lambda fd, addr, srv: MyHandler(fd, addr, srv)`): indirect calls on a
  bare class object stored in an `object` slot are not supported by PyAdamas.
- Request headers are bounded (_MAXLINE=65536, _MAXHEADERS=100).
- `log_message` writes to sys.stderr (override to silence or redirect).
"""

import net
import os
import sys
from http import HTTP_PHRASES, status_phrase
from http.client import _read_until_delim, _read_exact, _read_chunked, _parse_int_strict, _send_bytes, _MAXLINE, _MAXHEADERS
from urllib.error import HTTPMessage
from urllib.parse import unquote
from typing import cast


_MIME_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".wasm": "application/wasm",
    ".pdf": "application/pdf",
}


def _guess_mime(path: str) -> str:
    _, ext = os.path.splitext(path)
    v = _MIME_TYPES.get(ext.lower())
    if v is None:
        return "application/octet-stream"
    return v


def _validate_resp_header(keyword: str, value: str) -> None:
    if len(keyword) == 0:
        raise ValueError("Invalid header name: empty")
    i = 0
    while i < len(keyword):
        c = keyword[i]
        o = ord(c)
        if o <= 32 or o >= 127 or c == ":":
            raise ValueError("Invalid header name: " + keyword)
        i += 1
    i = 0
    while i < len(value):
        c2 = value[i]
        if c2 == "\r" or c2 == "\n" or ord(c2) == 0:
            raise ValueError("Invalid header value")
        i += 1


class _BodyReader:
    """In-memory request body reader exposing read() and readline()."""
    _data: bytes
    _pos: int

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0

    def read(self, size: int = -1) -> bytes:
        n = len(self._data)
        if size < 0 or self._pos + size > n:
            end = n
        else:
            end = self._pos + size
        out = self._data[self._pos:end]
        self._pos = end
        return out

    def readline(self, size: int = -1) -> bytes:
        n = len(self._data)
        if self._pos >= n:
            return b""
        nl = self._data.find(b"\n", self._pos)
        end = n if nl < 0 else nl + 1
        if size >= 0 and self._pos + size < end:
            end = self._pos + size
        out = self._data[self._pos:end]
        self._pos = end
        return out


class _SocketWriter:
    """Buffered/direct response writer over a `net` fd."""
    _fd: int

    def __init__(self, fd: int) -> None:
        self._fd = fd

    def write(self, data: bytes) -> int:
        if len(data) == 0:
            return 0
        _send_bytes(self._fd, -1, data)
        return len(data)

    def flush(self) -> None:
        pass


class BaseHTTPRequestHandler:
    """Base class for HTTP/1.1 request handlers."""
    server_version = "BaseHTTP/0.6"
    sys_version = "PyAdamas"
    protocol_version = "HTTP/1.0"
    client_address: tuple[str, int]
    server: "HTTPServer"
    _fd: int
    _buf: bytes
    requestline: str
    command: str
    path: str
    request_version: str
    headers: object
    rfile: _BodyReader
    wfile: _SocketWriter
    close_connection: bool
    _headers_buffer: list[str]
    _headers_sent: bool

    def __init__(self, fd: int, client_address: tuple[str, int],
                 server: "HTTPServer") -> None:
        self._fd = fd
        self._buf = b""
        self.client_address = client_address
        self.server = server
        self.requestline = ""
        self.command = ""
        self.path = ""
        self.request_version = ""
        self.headers = HTTPMessage("")
        self.rfile = _BodyReader(b"")
        self.wfile = _SocketWriter(fd)
        self.close_connection = True
        self._headers_buffer = []
        self._headers_sent = False
        self.handle()

    def version_string(self) -> str:
        return self.server_version + " " + self.sys_version

    def log_message(self, msg: str) -> None:
        sys.stderr.write(self.client_address[0] + " - " + msg + "\n")

    def log_request(self, code: int) -> None:
        self.log_message('"' + self.requestline + '" ' + str(code))

    def log_error(self, msg: str) -> None:
        self.log_message("ERROR: " + msg)

    def send_response(self, code: int, message: str = "") -> None:
        self.log_request(code)
        self.send_response_only(code, message)
        self.send_header("Server", self.version_string())

    def send_response_only(self, code: int, message: str = "") -> None:
        phrase = message if len(message) > 0 else status_phrase(code)
        if len(phrase) > 0:
            self._headers_buffer.append(self.request_version + " " + str(code) + " " + phrase)
        else:
            self._headers_buffer.append(self.request_version + " " + str(code))

    def send_header(self, keyword: str, value: str) -> None:
        _validate_resp_header(keyword, value)
        self._headers_buffer.append(keyword + ": " + value)
        if keyword.lower() == "connection":
            if value.lower() == "close":
                self.close_connection = True
            elif value.lower() == "keep-alive":
                self.close_connection = False

    def end_headers(self) -> None:
        if len(self._headers_buffer) > 0:
            raw = "\r\n".join(self._headers_buffer) + "\r\n\r\n"
            self._headers_buffer = []
            self.wfile.write(raw.encode("latin-1"))
            self._headers_sent = True

    def send_error(self, code: int, message: str = "", explain: str = "") -> None:
        phrase = message if len(message) > 0 else status_phrase(code)
        body_text = str(code) + " " + phrase + "\n"
        if len(explain) > 0:
            body_text = body_text + explain + "\n"
        body = body_text.encode("utf-8")
        if len(self.request_version) == 0:
            self.request_version = "HTTP/1.1"
        self.send_response(code, phrase)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _parse_request(self, head_s: str) -> bool:
        lines = head_s.split("\r\n")
        if len(lines) == 0 or len(lines[0]) == 0:
            return False
        if len(lines) - 1 > _MAXHEADERS:
            self.send_error(431, "Request Header Fields Too Large")
            return False
        self.requestline = lines[0]
        words = lines[0].split(" ")
        if len(words) != 3:
            self.send_error(400, "Bad Request")
            return False
        cmd, target, version = words[0], words[1], words[2]
        if version != "HTTP/1.1" and version != "HTTP/1.0":
            self.send_error(505, "HTTP Version Not Supported")
            return False
        self.command = cmd
        self.path = target
        self.request_version = version
        hdrs: HTTPMessage = HTTPMessage(head_s)
        self.headers = hdrs
        conn = hdrs.get("connection")
        if conn is not None:
            low = str(conn).lower()
            if low == "close":
                self.close_connection = True
            elif low == "keep-alive":
                self.close_connection = False
        elif version == "HTTP/1.1":
            self.close_connection = False
        else:
            self.close_connection = True
        return True

    def _read_body(self) -> bytes:
        hdrs: HTTPMessage = self.headers
        te = hdrs.get("transfer-encoding")
        if te is not None and str(te).lower().find("chunked") >= 0:
            body, self._buf = _read_chunked(self._fd, -1, self._buf)
            return body
        cl = hdrs.get("content-length")
        if cl is not None:
            n = _parse_int_strict(str(cl), 10)
            body, self._buf = _read_exact(self._fd, -1, self._buf, n)
            return body
        return b""

    def _dispatch(self) -> None:
        c = self.command
        if c == "GET":
            self.do_GET()
        elif c == "HEAD":
            self.do_HEAD()
        elif c == "POST":
            self.do_POST()
        elif c == "PUT":
            self.do_PUT()
        elif c == "DELETE":
            self.do_DELETE()
        elif c == "OPTIONS":
            self.do_OPTIONS()
        elif c == "PATCH":
            self.do_PATCH()
        else:
            self.send_error(501, "Unsupported method (" + c + ")")

    def do_GET(self) -> None:
        self.send_error(501, "Unsupported method (GET)")

    def do_HEAD(self) -> None:
        self.send_error(501, "Unsupported method (HEAD)")

    def do_POST(self) -> None:
        self.send_error(501, "Unsupported method (POST)")

    def do_PUT(self) -> None:
        self.send_error(501, "Unsupported method (PUT)")

    def do_DELETE(self) -> None:
        self.send_error(501, "Unsupported method (DELETE)")

    def do_OPTIONS(self) -> None:
        self.send_error(501, "Unsupported method (OPTIONS)")

    def do_PATCH(self) -> None:
        self.send_error(501, "Unsupported method (PATCH)")

    def handle_one_request(self) -> None:
        self._headers_buffer = []
        self._headers_sent = False
        max_hdr_bytes = _MAXLINE * (_MAXHEADERS + 1)
        head_b, rest = _read_until_delim(self._fd, -1, self._buf,
                                         b"\r\n\r\n", max_hdr_bytes)
        if len(head_b) == 0:
            self.close_connection = True
            return
        self._buf = rest
        head_s = head_b.decode("latin-1")
        if not self._parse_request(head_s):
            self.close_connection = True
            return
        try:
            body = self._read_body()
        except Exception:
            self.send_error(400, "Bad Request")
            self.close_connection = True
            return
        self.rfile = _BodyReader(body)
        self._dispatch()

    def handle(self) -> None:
        self.close_connection = False
        self.handle_one_request()
        while not self.close_connection:
            self.handle_one_request()


def _safe_join_root(root: str, req_path: str) -> str:
    """Map a URL path strictly under `root`; return '' on traversal attempts."""
    p = req_path
    qpos = p.find("?")
    if qpos >= 0:
        p = p[:qpos]
    hpos = p.find("#")
    if hpos >= 0:
        p = p[:hpos]
    p = unquote(p)
    if p.find("\x00") >= 0 or p.find("\\") >= 0:
        return ""
    if not p.startswith("/"):
        return ""
    # Reject drive prefixes such as /C:/... or segments equal to ".."
    segs = p.split("/")
    clean: list[str] = []
    for seg in segs:
        if seg == "" or seg == ".":
            continue
        if seg == ".." or seg.find(":") >= 0:
            return ""
        clean.append(seg)
    full = root
    for seg in clean:
        full = os.path.join(full, seg)
    root_abs = os.path.realpath(root)
    full_abs = os.path.realpath(full)
    if full_abs == root_abs:
        return full_abs
    pref = root_abs
    if not pref.endswith(os.sep) and not pref.endswith("/"):
        pref = pref + os.sep
    if not full_abs.startswith(pref):
        # Also allow '/' separator on Windows where realpath may mix separators.
        pref_slash = root_abs
        if not pref_slash.endswith("/"):
            pref_slash = pref_slash + "/"
        if not full_abs.replace("\\", "/").startswith(pref_slash.replace("\\", "/")):
            return ""
    return full_abs


class SimpleHTTPRequestHandler(BaseHTTPRequestHandler):
    """Static GET/HEAD file handler scoped to `server.directory` (default '.')."""
    server_version = "SimpleHTTP/0.6"

    def _serve_file(self, send_body: bool) -> None:
        root = self.server.directory if len(self.server.directory) > 0 else "."
        full = _safe_join_root(root, self.path)
        if full == "":
            self.send_error(403, "Forbidden")
            return
        if os.path.isdir(full):
            idx = os.path.join(full, "index.html")
            if os.path.isfile(idx):
                full = idx
            else:
                self.send_error(404, "File not found")
                return
        if not os.path.isfile(full):
            self.send_error(404, "File not found")
            return
        f = open(full, "rb")
        raw = f.read()
        f.close()
        data: bytes = cast(bytes, raw)
        self.send_response(200)
        self.send_header("Content-Type", _guess_mime(full))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if send_body and len(data) > 0:
            self.wfile.write(data)

    def do_GET(self) -> None:
        self._serve_file(True)

    def do_HEAD(self) -> None:
        self._serve_file(False)


class HTTPServer:
    """Synchronous TCP HTTP/1.1 server backed by `net`."""
    allow_reuse_address = True
    server_address: tuple[str, int]
    server_name: str
    server_port: int
    directory: str
    _fd: int
    _handler_class: object
    _shutdown_req: bool

    def __init__(self, server_address: tuple[str, int], handler_class: object,
                 directory: str = ".") -> None:
        self.server_address = server_address
        self.server_name = server_address[0]
        self.directory = directory
        self._handler_class = handler_class
        self._shutdown_req = False
        fd = net.socket()
        if self.allow_reuse_address:
            sol = 65535 if sys.platform == "win32" else 1
            reuse = 4 if sys.platform == "win32" else 2
            net.setsockopt_int(fd, sol, reuse, 1)
        try:
            net.bind(fd, server_address[0], server_address[1])
            net.listen(fd, 128)
        except Exception:
            net.close(fd)
            raise
        self._fd = fd
        self.server_port = net.getsockname_port(fd)
        self.server_address = (server_address[0], self.server_port)

    def handle_request(self) -> None:
        conn = net.accept(self._fd)
        peer_host = net.getpeername_host(conn)
        try:
            hcls: object = self._handler_class
            hcls(conn, (peer_host, 0), self)
        finally:
            net.close(conn)

    def serve_forever(self, poll_interval: float = 0.5) -> None:
        self._shutdown_req = False
        ms = int(poll_interval * 1000.0)
        if ms < 10:
            ms = 10
        while not self._shutdown_req:
            if net.wait_readable(self._fd, ms):
                if self._shutdown_req:
                    break
                self.handle_request()

    def shutdown(self) -> None:
        self._shutdown_req = True

    def server_close(self) -> None:
        if self._fd >= 0:
            fd = self._fd
            self._fd = -1
            net.close(fd)

    def __enter__(self) -> "HTTPServer":
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> bool:
        self.server_close()
        return False
