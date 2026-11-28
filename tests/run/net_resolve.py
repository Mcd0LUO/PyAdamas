# net.resolve（0.752）：DNS/IPv4 解析（getaddrinfo 阻塞；M=1 语义与 CPython 一致）。
import net

h = net.resolve("localhost")
print(h)
print(net.resolve("127.0.0.1"))

# 解析后用返回的地址真的连一次 loopback TCP（解析 → connect 全链路）。
srv = net.socket()
net.bind(srv, "127.0.0.1", 0)
port = net.getsockname_port(srv)
net.listen(srv, 4)
c = net.socket()
net.connect(c, net.resolve("localhost"), port)
a = net.accept(srv)
net.send_all(c, b"ok")
print(len(net.recv(a, 2)))
net.close(a)
net.close(c)
net.close(srv)

# --- expect ---
# 127.0.0.1
# 127.0.0.1
# 2
