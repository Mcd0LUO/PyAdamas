# net UDP edges (0.825): non-blocking empty read, zero-timeout poll, DNS failure path.
import net

s = net.socket_dgram()
net.bind(s, "127.0.0.1", 0)
port = net.getsockname_port(s)

# Timeout 0: no data should return False immediately.
print(net.wait_readable(s, 0))

# Non-blocking empty read: should raise OSError (EWOULDBLOCK).
net.set_nonblocking(s, True)
try:
    net.recvfrom(s, 16)
    print(False)
except OSError:
    print(True)
net.set_nonblocking(s, False)

# Self-send: UDP loopback is readable and content matches.
net.sendto(s, b"ping", "127.0.0.1", port)
data, host, port2 = net.recvfrom(s, 16)
print(data)
print(host)
print(port2 == port)

# DNS failure path: invalid hostname should raise OSError.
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
