# net 原生 socket 模块（0.735）：socketpair / TCP loopback / 非阻塞 / shutdown
# 只打印确定性的布尔/整数，不打印端口号（每次随机）。
import net
from net import socketpair, recv

a, b = socketpair()
print(a >= 0 and b >= 0)
print(net.send(a, b"hello"))
print(recv(b, 5) == b"hello")
print(net.send_all(a, b"abc"))
print(recv(b, 3) == b"abc")

# shutdown(SHUT_WR) 后对端读到 EOF
net.shutdown(a, 1)
print(recv(b, 3) == b"")
net.close(a)
net.close(b)

# TCP loopback：bind 端口 0 让内核选端口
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

# 非阻塞：没有数据时 recv 抛 BlockingIOError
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

# shutdown 参数错误 → ValueError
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
