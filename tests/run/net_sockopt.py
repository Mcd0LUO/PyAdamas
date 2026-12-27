# net.setsockopt_int / getsockopt_int use the target platform's native values.
import net
import sys

level = 65535 if sys.platform == "win32" else 1
reuse = 4 if sys.platform == "win32" else 2

s = net.socket()
net.setsockopt_int(s, level, reuse, 1)
print(net.getsockopt_int(s, level, reuse))
net.bind(s, "127.0.0.1", 0)
print(net.getsockname_port(s) > 0)
net.close(s)

# Real use: restart listening right after SO_REUSEADDR (no error in the TIME_WAIT case).
a = net.socket()
net.setsockopt_int(a, level, reuse, 1)
net.bind(a, "127.0.0.1", 0)
port = net.getsockname_port(a)
net.listen(a, 4)
net.close(a)
b = net.socket()
net.setsockopt_int(b, level, reuse, 1)
net.bind(b, "127.0.0.1", port)
print("rebind ok")
net.close(b)

# --- expect ---
# 1
# True
# rebind ok
