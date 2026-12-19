# pyadamas: posix-only
# net.setsockopt_int / getsockopt_int（0.756）：通用 int 套接字选项。
# 数值用 Linux 口径：SOL_SOCKET=1、SO_REUSEADDR=2。
import net

s = net.socket()
net.setsockopt_int(s, 1, 2, 1)
print(net.getsockopt_int(s, 1, 2))
net.bind(s, "127.0.0.1", 0)
print(net.getsockname_port(s) > 0)
net.close(s)

# 真实用途：SO_REUSEADDR 后立刻重启监听（TIME_WAIT 场景不报错）。
a = net.socket()
net.setsockopt_int(a, 1, 2, 1)
net.bind(a, "127.0.0.1", 0)
port = net.getsockname_port(a)
net.listen(a, 4)
net.close(a)
b = net.socket()
net.setsockopt_int(b, 1, 2, 1)
net.bind(b, "127.0.0.1", port)
print("rebind ok")
net.close(b)

# --- expect ---
# 1
# True
# rebind ok
