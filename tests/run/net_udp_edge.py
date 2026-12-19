# net UDP 边界（0.825）：非阻塞空读、超时 0 的 poll、DNS 失败路径。
import net

s = net.socket_dgram()
net.bind(s, "127.0.0.1", 0)
port = net.getsockname_port(s)

# 超时 0：无数据应立即返回 False。
print(net.wait_readable(s, 0))

# 非阻塞空读：应抛 OSError（EWOULDBLOCK）。
net.set_nonblocking(s, True)
try:
    net.recvfrom(s, 16)
    print(False)
except OSError:
    print(True)
net.set_nonblocking(s, False)

# 自发自收：UDP loopback 可读且内容一致。
net.sendto(s, b"ping", "127.0.0.1", port)
data, host, port2 = net.recvfrom(s, 16)
print(data)
print(host)
print(port2 == port)

# DNS 失败路径：非法主机名应抛 OSError。
try:
    net.resolve("no-such-host.invalid.")
    print(False)
except OSError:
    print(True)

net.close(s)

# --- expect ---
# False
# True
# b'ping'
# 127.0.0.1
# True
# True
