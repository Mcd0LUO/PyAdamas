# pyadamas: posix-only
# net 读缓冲语义（netio4）：stream recv 的短读/EOF/wait_readable/SHUT_RD/
# 非阻塞 EAGAIN 行为必须在「有/无运行期读缓冲」（PYADAMAS_NET_RECVBUF=1/0）下逐字节一致。
import net

# 1) 短读：一次 send 100B，recv(10) 只给 10B，剩余数据仍可读
a, b = net.socketpair()
net.send_all(a, b"x" * 100)
print(net.recv(b, 10) == b"x" * 10)
print(net.wait_readable(b, 0))          # 还有 90B 可读（内核队列或运行期缓冲）
print(len(net.recv(b, 1000)))           # 一次拿光剩余 90B
print(net.wait_readable(b, 0))          # 读空后不可读

# 2) EOF：对端 SHUT_WR 后 recv 返回空 bytes，重复 recv 仍为空
net.shutdown(a, 1)
print(net.recv(b, 10))
print(net.recv(b, 10))
print(net.wait_readable(b, 0))          # EOF 可读（read 立即返回 0）
net.close(a)
net.close(b)

# 3) SHUT_RD：Linux 只禁止后续接收、不丢弃已排队数据 —— 缓冲里的同批字节
#    必须仍可读（读完后才返回空），与无缓冲路径逐字节一致
a2, b2 = net.socketpair()
net.send_all(a2, b"y" * 100)
print(len(net.recv(b2, 10)))            # 消费 10B（其余进运行期缓冲/内核队列）
net.shutdown(b2, 0)
print(net.recv(b2, 100))                # 排队数据仍返回
print(net.recv(b2, 10))                 # 排空后读到空
net.close(a2)
net.close(b2)

# 4) 显式非阻塞 fd 无数据：仍抛 BlockingIOError（不被运行期缓冲吞掉）
a3, b3 = net.socketpair()
net.set_nonblocking(b3, True)
try:
    net.recv(b3, 4)
    print("no raise")
except BlockingIOError:
    print("BlockingIOError")
net.close(a3)
net.close(b3)

print("recvbuf semantics ok")

# --- expect ---
# True
# True
# 90
# False
# b''
# b''
# True
# 10
# b'yyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy'
# b''
# BlockingIOError
# recvbuf semantics ok
