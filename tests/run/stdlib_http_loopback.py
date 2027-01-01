# http / http.client / http.server: status constants, loopback HTTP/1.1 client/server,
# chunked encoding, keep-alive, HEAD/204/501, CRLF guard, and SimpleHTTPRequestHandler.
import os
import shutil
import tempfile
from http import HTTPStatus, HTTPMethod, status_phrase
from http.client import HTTPConnection, HTTPSConnection
from http.server import HTTPServer, BaseHTTPRequestHandler, SimpleHTTPRequestHandler


class AppHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, msg: str) -> None:
        pass

    def do_GET(self) -> None:
        if self.path == "/hello":
            body = b"hello http"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/chunked":
            self.send_response(HTTPStatus.OK)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"6\r\nhello \r\n6\r\nworld!\r\n0\r\n\r\n")
        elif self.path == "/empty":
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Connection", "close")
            self.end_headers()
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_HEAD(self) -> None:
        if self.path == "/hello":
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "10")
            self.end_headers()
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        body = self.rfile.read()
        self.send_response(HTTPStatus.CREATED)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def make_app(fd: int, addr: tuple[str, int], srv: HTTPServer) -> BaseHTTPRequestHandler:
    return AppHandler(fd, addr, srv)


def serve_n(srv: HTTPServer, n: int) -> None:
    i = 0
    while i < n:
        srv.handle_request()
        i += 1


print(HTTPStatus.OK, HTTPStatus.NOT_FOUND, HTTPStatus.CONTENT_TOO_LARGE, HTTPMethod.GET)
print(status_phrase(200), status_phrase(418), status_phrase(422))

# HTTPSConnection fails explicitly without TLS.
try:
    hc = HTTPSConnection("example.com", 443)
    hc.connect()
    print("UNEXPECTED HTTPS")
except NotImplementedError:
    print("https_rejected")

# App server round-trip: keep-alive GET + POST + HEAD + chunked + 204 + 501
srv = HTTPServer(("127.0.0.1", 0), make_app)
port = srv.server_port
# 4 client connections: (GET+POST keep-alive), (HEAD), (chunked), (204), (DELETE->501) -> 5 accepts
h = go serve_n(srv, 5)

# Connection 1: keep-alive GET /hello then POST /echo
c1 = HTTPConnection("127.0.0.1", port, timeout=5.0)
c1.request("GET", "/hello")
r1 = c1.getresponse()
print(r1.status, r1.reason, r1.read().decode("utf-8"), r1.getheader("content-type"))
c1.request("POST", "/echo", body=b"abc123", headers={"X-Test": "1"})
r2 = c1.getresponse()
print(r2.status, r2.read().decode("utf-8"))
c1.close()

# Connection 2: HEAD /hello
c2 = HTTPConnection("127.0.0.1", port, timeout=5.0)
c2.request("HEAD", "/hello", headers={"Connection": "close"})
r3 = c2.getresponse()
print(r3.status, len(r3.read()), r3.getheader("Content-Length"))
c2.close()

# Connection 3: chunked response
c3 = HTTPConnection("127.0.0.1", port, timeout=5.0)
c3.request("GET", "/chunked", headers={"Connection": "close"})
r4 = c3.getresponse()
print(r4.status, r4.read().decode("utf-8"))
c3.close()

# Connection 4: 204 No Content
c4 = HTTPConnection("127.0.0.1", port, timeout=5.0)
c4.request("GET", "/empty")
r5 = c4.getresponse()
print(r5.status, len(r5.read()))
c4.close()

# Connection 5: unsupported method -> 501 + CRLF injection guard
c5 = HTTPConnection("127.0.0.1", port, timeout=5.0)
c5.request("DELETE", "/x", headers={"Connection": "close"})
r6 = c5.getresponse()
print(r6.status)
c5.close()

join(h)
srv.server_close()

# CRLF header injection guard
c_bad = HTTPConnection("127.0.0.1", 80)
try:
    c_bad.putrequest("GET", "/")
    c_bad.putheader("X-Bad", "ok\r\nInjected: yes")
    print("UNEXPECTED CRLF")
except ValueError:
    print("crlf_rejected")
c_bad.close()

# SimpleHTTPRequestHandler: serve temp file, reject traversal, 404 missing
class QuietSimpleHandler(SimpleHTTPRequestHandler):
    def log_message(self, msg: str) -> None:
        pass


def make_simple(fd: int, addr: tuple[str, int], srv: HTTPServer) -> BaseHTTPRequestHandler:
    return QuietSimpleHandler(fd, addr, srv)


tmp = tempfile.mkdtemp(prefix="pa_http_")
wf = open(os.path.join(tmp, "hi.txt"), "wb")
wf.write("static ok")
wf.close()

fsrv = HTTPServer(("127.0.0.1", 0), make_simple, directory=tmp)
fport = fsrv.server_port
fh = go serve_n(fsrv, 3)

fc1 = HTTPConnection("127.0.0.1", fport, timeout=5.0)
fc1.request("GET", "/hi.txt")
fr1 = fc1.getresponse()
print(fr1.status, fr1.getheader("Content-Type"), fr1.read().decode("utf-8"))
fc1.close()

fc2 = HTTPConnection("127.0.0.1", fport, timeout=5.0)
fc2.request("GET", "/../secret.txt")
fr2 = fc2.getresponse()
print(fr2.status)
fc2.close()

fc3 = HTTPConnection("127.0.0.1", fport, timeout=5.0)
fc3.request("GET", "/missing.txt")
fr3 = fc3.getresponse()
print(fr3.status)
fc3.close()

join(fh)
fsrv.server_close()
shutil.rmtree(tmp)

# --- expect ---
# 200 404 413 GET
# OK I'm a Teapot Unprocessable Content
# https_rejected
# 200 OK hello http text/plain
# 201 abc123
# 200 0 10
# 200 hello world!
# 204 0
# 501
# crlf_rejected
# 200 text/plain; charset=utf-8 static ok
# 403
# 404
