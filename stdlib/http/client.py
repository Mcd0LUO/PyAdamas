"""HTTP/1.1 client built on PyAdamas's native `net` module.

Provides HTTPConnection, HTTPResponse, HTTPMessage (re-exported from
urllib.error), standard status code constants, `responses`, and the
HTTPException hierarchy. No extra C glue is linked; HTTPS requires TLS and is
deliberately rejected in HTTPSConnection (use urllib.request for HTTPS).

Semantic boundaries:
- Only IPv4/hostname TCP via `net` (no TLS/HTTPS, no HTTP/2, no proxy tunnels).
- Supports Content-Length, Transfer-Encoding: chunked, read-until-EOF, HEAD/
  1xx/204/304 empty-body rules, and keep-alive connection reuse.
- Request methods, request targets and header names/values reject CR/LF/NUL
  (and ':' / whitespace in names, whitespace in methods/targets) to prevent
  header injection and request smuggling.
- Header blocks and line lengths are bounded (_MAXLINE=65536, _MAXHEADERS=100).
- `timeout` is in seconds; negative values wait indefinitely via `net`.
"""

import net
from http import HTTP_PHRASES, status_phrase
from urllib.error import HTTPMessage
from typing import cast

HTTP_PORT: int = 80
HTTPS_PORT: int = 443

_MAXLINE: int = 65536
_MAXHEADERS: int = 100
_RECV_CHUNK: int = 8192

# Module-level status code aliases matching CPython http.client.
CONTINUE: int = 100
SWITCHING_PROTOCOLS: int = 101
PROCESSING: int = 102
EARLY_HINTS: int = 103
OK: int = 200
CREATED: int = 201
ACCEPTED: int = 202
NON_AUTHORITATIVE_INFORMATION: int = 203
NO_CONTENT: int = 204
RESET_CONTENT: int = 205
PARTIAL_CONTENT: int = 206
MULTIPLE_CHOICES: int = 300
MOVED_PERMANENTLY: int = 301
FOUND: int = 302
SEE_OTHER: int = 303
NOT_MODIFIED: int = 304
USE_PROXY: int = 305
TEMPORARY_REDIRECT: int = 307
PERMANENT_REDIRECT: int = 308
BAD_REQUEST: int = 400
UNAUTHORIZED: int = 401
PAYMENT_REQUIRED: int = 402
FORBIDDEN: int = 403
NOT_FOUND: int = 404
METHOD_NOT_ALLOWED: int = 405
NOT_ACCEPTABLE: int = 406
PROXY_AUTHENTICATION_REQUIRED: int = 407
REQUEST_TIMEOUT: int = 408
CONFLICT: int = 409
GONE: int = 410
LENGTH_REQUIRED: int = 411
PRECONDITION_FAILED: int = 412
CONTENT_TOO_LARGE: int = 413
URI_TOO_LONG: int = 414
UNSUPPORTED_MEDIA_TYPE: int = 415
RANGE_NOT_SATISFIABLE: int = 416
EXPECTATION_FAILED: int = 417
IM_A_TEAPOT: int = 418
UNPROCESSABLE_CONTENT: int = 422
TOO_MANY_REQUESTS: int = 429
REQUEST_HEADER_FIELDS_TOO_LARGE: int = 431
INTERNAL_SERVER_ERROR: int = 500
NOT_IMPLEMENTED: int = 501
BAD_GATEWAY: int = 502
SERVICE_UNAVAILABLE: int = 503
GATEWAY_TIMEOUT: int = 504
HTTP_VERSION_NOT_SUPPORTED: int = 505

responses: dict[int, str] = HTTP_PHRASES


class HTTPException(Exception):
    pass


class NotConnected(HTTPException):
    pass


class InvalidURL(HTTPException):
    pass


class UnknownProtocol(HTTPException):
    pass


class UnknownTransferEncoding(HTTPException):
    pass


class UnimplementedFileMode(HTTPException):
    pass


class IncompleteRead(HTTPException):
    pass


class ImproperConnectionState(HTTPException):
    pass


class CannotSendRequest(ImproperConnectionState):
    pass


class CannotSendHeader(ImproperConnectionState):
    pass


class ResponseNotReady(ImproperConnectionState):
    pass


class BadStatusLine(HTTPException):
    pass


class LineTooLong(HTTPException):
    pass


class RemoteDisconnected(ConnectionResetError):
    pass


def _is_ws_or_ctl(c: str) -> bool:
    o = ord(c)
    return o <= 32 or o == 127


def _validate_method(method: str) -> None:
    if len(method) == 0:
        raise ValueError("HTTP method must not be empty")
    i = 0
    while i < len(method):
        if _is_ws_or_ctl(method[i]):
            raise ValueError("Method cannot contain control characters or whitespace")
        i += 1


def _validate_target(url: str) -> None:
    i = 0
    while i < len(url):
        if _is_ws_or_ctl(url[i]):
            raise InvalidURL("URL cannot contain control characters or whitespace")
        i += 1


def _validate_header_name(name: str) -> None:
    if len(name) == 0:
        raise ValueError("Invalid header name: empty")
    i = 0
    while i < len(name):
        c = name[i]
        o = ord(c)
        if o <= 32 or o >= 127 or c == ":":
            raise ValueError("Invalid header name: " + name)
        i += 1


def _validate_header_value(val: str) -> None:
    i = 0
    while i < len(val):
        c = val[i]
        if c == "\r" or c == "\n" or ord(c) == 0:
            raise ValueError("Invalid return character or leading space in header value")
        i += 1


def _parse_int_strict(s: str, base: int) -> int:
    t = s.strip()
    if len(t) == 0:
        raise ValueError("empty integer")
    i = 0
    while i < len(t):
        c = t[i]
        if base == 10:
            if not (c >= "0" and c <= "9"):
                raise ValueError("invalid decimal integer: " + s)
        else:
            ok = (c >= "0" and c <= "9") or (c >= "a" and c <= "f") or (c >= "A" and c <= "F")
            if not ok:
                raise ValueError("invalid hex integer: " + s)
        i += 1
    return int(t, base)


def _recv_some(fd: int, timeout_ms: int, n: int) -> bytes:
    if timeout_ms >= 0:
        if not net.wait_readable(fd, timeout_ms):
            raise TimeoutError("timed out")
    return net.recv(fd, n)


def _send_bytes(fd: int, timeout_ms: int, data: bytes) -> None:
    if timeout_ms < 0:
        sent = net.send_all(fd, data)
        if sent < len(data):
            raise BrokenPipeError("socket connection broken")
        return
    total = len(data)
    off = 0
    while off < total:
        if not net.wait_writable(fd, timeout_ms):
            raise TimeoutError("timed out")
        sent = net.send(fd, data[off:total])
        if sent <= 0:
            raise BrokenPipeError("socket connection broken")
        off += sent


def _parse_status_line(line: str) -> tuple[int, int, str]:
    if not line.startswith("HTTP/"):
        raise BadStatusLine(line)
    sp = line.find(" ")
    if sp < 0:
        raise BadStatusLine(line)
    ver_str = line[:sp]
    if ver_str == "HTTP/1.1":
        version = 11
    elif ver_str == "HTTP/1.0":
        version = 10
    elif ver_str == "HTTP/0.9":
        version = 9
    else:
        raise UnknownProtocol(ver_str)
    rest = line[sp + 1:].lstrip(" ")
    sp2 = rest.find(" ")
    if sp2 < 0:
        code_str = rest
        reason = ""
    else:
        code_str = rest[:sp2]
        reason = rest[sp2 + 1:]
    if len(code_str) != 3:
        raise BadStatusLine(line)
    code = _parse_int_strict(code_str, 10)
    if code < 100 or code > 999:
        raise BadStatusLine(line)
    return (version, code, reason)


def parse_headers(raw_header_block: str) -> HTTPMessage:
    """Parse an HTTP header block (including start line) into an HTTPMessage."""
    return HTTPMessage(raw_header_block)


def _read_until_delim(fd: int, timeout_ms: int, buf: bytes, delim: bytes,
                      max_bytes: int) -> tuple[bytes, bytes]:
    dlen = len(delim)
    pos = buf.find(delim)
    if pos >= 0:
        return (buf[:pos], buf[pos + dlen:])
    if len(buf) > max_bytes:
        raise LineTooLong("header line")
    parts: list[bytes] = []
    total = len(buf)
    if total > 0:
        parts.append(buf)
    tail = buf[total - (dlen - 1):] if dlen > 1 and total >= dlen - 1 else buf
    while True:
        chunk = _recv_some(fd, timeout_ms, _RECV_CHUNK)
        if len(chunk) == 0:
            return (b"", b"")
        if dlen == 1:
            cpos = chunk.find(delim)
            if cpos >= 0:
                if len(parts) == 0:
                    return (chunk[:cpos], chunk[cpos + 1:])
                parts.append(chunk[:cpos])
                return (b"".join(parts), chunk[cpos + 1:])
        else:
            probe = tail + chunk
            ppos = probe.find(delim)
            if ppos >= 0:
                tlen = len(tail)
                if ppos >= tlen:
                    cpos = ppos - tlen
                    if len(parts) == 0:
                        return (chunk[:cpos], chunk[cpos + dlen:])
                    parts.append(chunk[:cpos])
                    return (b"".join(parts), chunk[cpos + dlen:])
                full = b"".join(parts) + chunk
                fpos = total - tlen + ppos
                return (full[:fpos], full[fpos + dlen:])
            plen = len(probe)
            tail = probe[plen - (dlen - 1):] if plen >= dlen - 1 else probe
        parts.append(chunk)
        total += len(chunk)
        if total > max_bytes:
            raise LineTooLong("header line")


def _read_exact(fd: int, timeout_ms: int, buf: bytes, n: int) -> tuple[bytes, bytes]:
    total = len(buf)
    if total >= n:
        return (buf[:n], buf[n:])
    parts: list[bytes] = []
    if total > 0:
        parts.append(buf)
    while total < n:
        need = n - total
        if need > _RECV_CHUNK:
            need = _RECV_CHUNK
        chunk = _recv_some(fd, timeout_ms, need)
        if len(chunk) == 0:
            raise IncompleteRead("IncompleteRead(" + str(total) + " bytes read, " +
                                 str(n - total) + " more expected)")
        parts.append(chunk)
        total += len(chunk)
    full = parts[0] if len(parts) == 1 else b"".join(parts)
    return (full[:n], full[n:])


def _read_chunked(fd: int, timeout_ms: int, buf: bytes) -> tuple[bytes, bytes]:
    parts: list[bytes] = []
    cur = buf
    while True:
        line_b, cur = _read_until_delim(fd, timeout_ms, cur, b"\r\n", _MAXLINE)
        if len(line_b) == 0 and len(cur) == 0:
            raise IncompleteRead("unexpected EOF while reading chunk size")
        line_s = line_b.decode("latin-1")
        semi = line_s.find(";")
        if semi >= 0:
            line_s = line_s[:semi]
        size = _parse_int_strict(line_s, 16)
        if size == 0:
            # Consume optional trailer headers up to empty line.
            hcount = 0
            while True:
                tline, cur = _read_until_delim(fd, timeout_ms, cur, b"\r\n", _MAXLINE)
                if len(tline) == 0:
                    break
                hcount += 1
                if hcount > _MAXHEADERS:
                    raise HTTPException("got more than " + str(_MAXHEADERS) + " trailers")
            return (b"".join(parts), cur)
        data, cur = _read_exact(fd, timeout_ms, cur, size)
        parts.append(data)
        crlf, cur = _read_exact(fd, timeout_ms, cur, 2)
        if crlf != b"\r\n":
            raise IncompleteRead("missing CRLF after chunk body")


class HTTPResponse:
    """Buffered HTTP/1.1 response returned by HTTPConnection.getresponse()."""
    status: int
    code: int
    reason: str
    version: int
    headers: HTTPMessage
    msg: HTTPMessage
    closed: bool
    _body: bytes
    _pos: int

    def __init__(self, version: int, status: int, reason: str,
                 headers: HTTPMessage, body: bytes) -> None:
        self.version = version
        self.status = status
        self.code = status
        self.reason = reason
        self.headers = headers
        self.msg = headers
        self.closed = False
        self._body = body
        self._pos = 0

    def read(self, amt: int = -1) -> bytes:
        if self.closed:
            return b""
        n = len(self._body)
        if amt < 0 or self._pos + amt > n:
            end = n
        else:
            end = self._pos + amt
        out = self._body[self._pos:end]
        self._pos = end
        return out

    def readline(self, limit: int = -1) -> bytes:
        if self.closed:
            return b""
        n = len(self._body)
        if self._pos >= n:
            return b""
        nl = self._body.find(b"\n", self._pos)
        end = n if nl < 0 else nl + 1
        if limit >= 0 and self._pos + limit < end:
            end = self._pos + limit
        out = self._body[self._pos:end]
        self._pos = end
        return out

    def getheader(self, name: str, default: object = None) -> object:
        return self.headers.get(name, default)

    def getheaders(self) -> list[tuple[str, str]]:
        return self.headers.items()

    def close(self) -> None:
        self.closed = True

    def __enter__(self) -> "HTTPResponse":
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> bool:
        self.close()
        return False


class HTTPConnection:
    """Synchronous HTTP/1.1 client connection backed by `net`."""
    host: str
    port: int
    timeout: float
    _fd: int
    _buf: bytes
    _state: int  # 0=idle, 1=request-started, 2=request-sent
    _method: str
    _req_lines: list[str]
    _debuglevel: int

    def __init__(self, host: str, port: int = 80, timeout: float = -1.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._fd = -1
        self._buf = b""
        self._state = 0
        self._method = ""
        self._req_lines = []
        self._debuglevel = 0

    def _timeout_ms(self) -> int:
        if self.timeout < 0.0:
            return -1
        return int(self.timeout * 1000.0)

    def set_debuglevel(self, level: int) -> None:
        self._debuglevel = level

    def connect(self) -> None:
        if self._fd >= 0:
            return
        ip = net.resolve(self.host)
        fd = net.socket()
        try:
            net.connect(fd, ip, self.port)
        except Exception:
            net.close(fd)
            raise
        self._fd = fd
        self._buf = b""

    def close(self) -> None:
        if self._fd >= 0:
            fd = self._fd
            self._fd = -1
            net.close(fd)
        self._buf = b""
        self._state = 0
        self._req_lines = []

    def putrequest(self, method: str, url: str, skip_host: bool = False,
                   skip_accept_encoding: bool = False) -> None:
        if self._state != 0:
            raise CannotSendRequest("Request-started")
        _validate_method(method)
        target = url if len(url) > 0 else "/"
        _validate_target(target)
        self._method = method
        self._req_lines = [method + " " + target + " HTTP/1.1"]
        self._state = 1
        if not skip_host:
            host_hdr = self.host
            if self.port != HTTP_PORT:
                host_hdr = host_hdr + ":" + str(self.port)
            self.putheader("Host", host_hdr)
        if not skip_accept_encoding:
            self.putheader("Accept-Encoding", "identity")

    def putheader(self, header: str, value: object) -> None:
        if self._state != 1:
            raise CannotSendHeader()
        _validate_header_name(header)
        val = str(value)
        _validate_header_value(val)
        self._req_lines.append(header + ": " + val)

    def endheaders(self, message_body: object = None) -> None:
        if self._state != 1:
            raise CannotSendHeader()
        raw = "\r\n".join(self._req_lines) + "\r\n\r\n"
        self._req_lines = []
        hdr_bytes = raw.encode("latin-1")
        if message_body is not None:
            body_bytes: bytes
            if isinstance(message_body, str):
                mb_s: str = message_body
                body_bytes = mb_s.encode("utf-8")
            else:
                mb_b: bytes = message_body
                body_bytes = mb_b
            if len(body_bytes) <= 65536:
                self.send(hdr_bytes + body_bytes)
            else:
                self.send(hdr_bytes)
                self.send(body_bytes)
        else:
            self.send(hdr_bytes)
        self._state = 2

    def send(self, data: object) -> None:
        if self._fd < 0:
            self.connect()
        if isinstance(data, str):
            ds: str = data
            payload = ds.encode("latin-1")
        else:
            db: bytes = data
            payload = db
        if len(payload) > 0:
            _send_bytes(self._fd, self._timeout_ms(), payload)

    def request(self, method: str, url: str, body: object = None,
                headers: object = None) -> None:
        skip_host = False
        skip_ae = False
        has_cl = False
        has_te = False
        hdr_pairs: list[tuple[str, str]] = []
        if headers is not None:
            hmap: dict[str, object] = headers
            for k in hmap:
                v = str(hmap[k])
                low = k.lower()
                if low == "host":
                    skip_host = True
                elif low == "accept-encoding":
                    skip_ae = True
                elif low == "content-length":
                    has_cl = True
                elif low == "transfer-encoding":
                    has_te = True
                hdr_pairs.append((k, v))
        self.putrequest(method, url, skip_host=skip_host,
                        skip_accept_encoding=skip_ae)
        payload: bytes = b""
        has_body = False
        if body is not None:
            has_body = True
            if isinstance(body, str):
                bs: str = body
                payload = bs.encode("utf-8")
            else:
                bb: bytes = body
                payload = bb
        if has_body and (not has_cl) and (not has_te):
            self.putheader("Content-Length", str(len(payload)))
        for p in hdr_pairs:
            self.putheader(p[0], p[1])
        if has_body:
            self.endheaders(payload)
        else:
            self.endheaders()

    def _read_header_block(self) -> tuple[int, int, str, HTTPMessage, bytes]:
        tmo = self._timeout_ms()
        max_hdr_bytes = _MAXLINE * (_MAXHEADERS + 1)
        while True:
            head_b, rest = _read_until_delim(self._fd, tmo, self._buf,
                                             b"\r\n\r\n", max_hdr_bytes)
            if len(head_b) == 0:
                raise RemoteDisconnected("Remote end closed connection without response")
            self._buf = rest
            head_s = head_b.decode("latin-1")
            lines = head_s.split("\r\n")
            if len(lines) - 1 > _MAXHEADERS:
                raise HTTPException("got more than " + str(_MAXHEADERS) + " headers")
            version, code, reason = _parse_status_line(lines[0])
            if code >= 100 and code < 200 and code != 101:
                # Skip interim 1xx informational responses.
                continue
            msg = HTTPMessage(head_s)
            return (version, code, reason, msg, self._buf)

    def getresponse(self) -> HTTPResponse:
        if self._state != 2:
            raise ResponseNotReady("Request-sent")
        if self._fd < 0:
            raise NotConnected()
        tmo = self._timeout_ms()
        version, code, reason, msg, cur = self._read_header_block()
        will_close = False
        conn_hdr = msg.get("connection")
        if conn_hdr is not None and str(conn_hdr).lower().find("close") >= 0:
            will_close = True
        elif version == 10:
            if conn_hdr is None or str(conn_hdr).lower().find("keep-alive") < 0:
                will_close = True

        no_body = (self._method == "HEAD") or (code >= 100 and code < 200) or code == 204 or code == 304
        body = b""
        if no_body:
            self._buf = cur
        else:
            te_hdr = msg.get("transfer-encoding")
            cl_hdr = msg.get("content-length")
            if te_hdr is not None and str(te_hdr).lower().find("chunked") >= 0:
                body, self._buf = _read_chunked(self._fd, tmo, cur)
            elif cl_hdr is not None:
                cl = _parse_int_strict(str(cl_hdr), 10)
                body, self._buf = _read_exact(self._fd, tmo, cur, cl)
            else:
                # Read until EOF.
                parts: list[bytes] = [cur]
                while True:
                    chunk = _recv_some(self._fd, tmo, _RECV_CHUNK)
                    if len(chunk) == 0:
                        break
                    parts.append(chunk)
                body = b"".join(parts)
                self._buf = b""
                will_close = True

        self._state = 0
        if will_close:
            self.close()
        return HTTPResponse(version, code, reason, msg, body)

    def __enter__(self) -> "HTTPConnection":
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> bool:
        self.close()
        return False


class HTTPSConnection(HTTPConnection):
    """Placeholder matching CPython's name; fails explicitly without TLS."""

    def __init__(self, host: str, port: int = 443, timeout: float = -1.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._fd = -1
        self._buf = b""
        self._state = 0
        self._method = ""
        self._req_lines = []
        self._debuglevel = 0

    def connect(self) -> None:
        raise NotImplementedError(
            "http.client.HTTPSConnection requires TLS; use urllib.request for HTTPS"
        )
