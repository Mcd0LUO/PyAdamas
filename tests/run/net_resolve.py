# net.resolve (0.752): DNS/IPv4 resolution (getaddrinfo blocks; M=1 semantics match CPython).
import net

h = net.resolve("localhost")
print(h)
print(net.resolve("127.0.0.1"))

# After resolving, actually connect once to loopback TCP with the returned address (resolve -> connect path).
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
