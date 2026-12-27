# net native socket module (0.735): socketpair / TCP loopback / non-blocking / shutdown
# Prints only deterministic booleans/integers, never port numbers (random each run).
import net
from net import socketpair, recv

a, b = socketpair()
print(a >= 0 and b >= 0)
print(net.send(a, b"hello"))
print(recv(b, 5) == b"hello")
print(net.send_all(a, b"abc"))
print(recv(b, 3) == b"abc")

# After shutdown(SHUT_WR) the peer reads EOF
net.shutdown(a, 1)
print(recv(b, 3) == b"")
net.close(a)
net.close(b)

# TCP loopback: bind to port 0 lets the kernel pick the port
srv = net.socket()
net.bind(srv, "127.0.0.1", 0)
port = net.getsockname_port(srv)
print(port > 0)
net.listen(srv, 4)
cli = net.socket()
net.connect(cli, "127.0.0.1", port)
print(net.wait_readable(srv, 1000))
conn = net.accept(srv)
print(conn >= 0)
print(net.send(cli, b"ping"))
print(net.recv(conn, 4) == b"ping")
print(net.send_all(conn, b"pong"))
print(net.recv(cli, 4) == b"pong")
net.close(conn)
net.close(cli)
net.close(srv)

# Non-blocking: recv raises BlockingIOError when there is no data
x, y = socketpair()
net.set_nonblocking(y, True)
print(net.wait_readable(y, 0))
try:
    net.recv(y, 4)
    print("no-error")
except BlockingIOError:
    print("would-block")
net.set_nonblocking(y, False)
print(net.send(x, b"z"))
print(net.recv(y, 1) == b"z")

# Bad shutdown argument -> ValueError
try:
    net.shutdown(x, 9)
    print("no-error")
except ValueError:
    print("bad-how")
print(net.wait_writable(x, 1000))
net.close(x)
net.close(y)

# --- expect ---
# True
# 5
# True
# 3
# True
# True
# True
# True
# True
# 4
# True
# 4
# True
# False
# would-block
# 1
# True
# bad-how
# True
