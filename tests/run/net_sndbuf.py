# pyadamas: posix-only
# net 发送侧跨调用合并语义（netio7）：PYADAMAS_NET_SNDBUF 默认开时，vthread
# 里的连续 send_all 会被聚合进 per-fd 私有缓冲；数据必须在 vthread 退出/挂起/
# close/shutdown/send/recv/wait 前进入内核，且与 =0 旧路径逐字节一致。
import net

# 1) vthread 正常退出：聚合未满的小段数据由退出钩子发完（对端 join 后能读全）
def send3(a: int) -> None:
    net.send_all(a, b"abc")
    net.send_all(a, b"def")
    net.send_all(a, b"ghi")

a, b = net.socketpair()
h = go send3(a)
join(h)
print(net.recv(b, 100))
net.close(a)
net.close(b)

# 2) vthread 挂起（sleep）前尽力冲刷：对端 vthread 阻塞等数据时必须能拿到
def sleeper(a: int) -> None:
    net.send_all(a, b"hello")
    sleep(5)
    net.send_all(a, b"world")
    net.close(a)

def reader(b: int) -> None:
    print(net.recv(b, 5), net.recv(b, 5))
    net.close(b)

a, b = net.socketpair()
h1 = go reader(b)
h2 = go sleeper(a)
join(h1)
join(h2)

# 3) 顺序：send_all 进缓冲后，同 fd 的 send 直接路径必须先把缓冲冲掉
def order(a: int) -> None:
    net.send_all(a, b"A" * 100)
    print(net.send(a, b"B" * 100))
    print(net.send(a, b"C" * 100))
    net.close(a)

a, b = net.socketpair()
h = go order(a)
join(h)
got = b""
while len(got) < 300:
    d = net.recv(b, 1000)
    if len(d) == 0:
        break
    got += d
print(len(got), got == b"A" * 100 + b"B" * 100 + b"C" * 100)
net.close(b)

# 4) ping-pong：send_all 进缓冲后立刻 recv 同 fd —— recv 入口/挂起钩子必须先冲刷
def pong(a: int) -> None:
    for i in range(50):
        net.recv(a, 8)
        net.send_all(a, b"12345678")
    net.close(a)

def ping(b: int) -> None:
    ok = 0
    for i in range(50):
        net.send_all(b, b"12345678")
        if net.recv(b, 8) == b"12345678":
            ok += 1
    print("pingpong", ok)
    net.close(b)

a, b = net.socketpair()
h1 = go pong(a)
h2 = go ping(b)
join(h1)
join(h2)

# 5) close 前冲刷：send_all 成功过的数据不能因 close 丢
def send_close(a: int) -> None:
    net.send_all(a, b"z" * 1000)
    net.close(a)

a, b = net.socketpair()
h = go send_close(a)
join(h)
n = 0
while True:
    d = net.recv(b, 2000)
    if len(d) == 0:
        break
    n += len(d)
print(n)
net.close(b)

# 6) shutdown(SHUT_WR) 之前冲刷：FIN 必须在数据之后
def shutwr(a: int) -> None:
    net.send_all(a, b"q" * 100)
    net.shutdown(a, 1)
    sleep(1)
    net.close(a)

a, b = net.socketpair()
h = go shutwr(a)
join(h)
print(net.recv(b, 200), net.recv(b, 10))
net.close(b)

# 7) 大块走直接路径（> 缓冲上限），跨多次 send 也能全收
def big(a: int) -> None:
    net.send_all(a, b"m" * 100000)
    net.close(a)

a, b = net.socketpair()
h = go big(a)
join(h)
n = 0
while n < 100000:
    d = net.recv(b, 65536)
    if len(d) == 0:
        break
    n += len(d)
print(n)
net.close(b)

# 8) 显式非阻塞 fd：send_all 的 BlockingIOError 语义不被缓冲吞掉（缓冲只在阻塞 fd 生效）
def nb_fill(a: int) -> None:
    net.set_nonblocking(a, True)
    chunk = b"x" * 65536
    hit = 0
    for i in range(64):
        try:
            net.send_all(a, chunk)
        except BlockingIOError:
            hit = 1
            break
    print("nb raise", hit)
    net.close(a)

a, b = net.socketpair()
h = go nb_fill(a)
join(h)
print(len(net.recv(b, 65536)))
net.close(b)

# 9) wait_writable/wait_readable 入口冲刷：缓冲里的数据先推给内核，等待立即就绪
def waitflush(a: int) -> None:
    net.send_all(a, b"w" * 10)
    print(net.wait_writable(a, 0))
    net.close(a)

a, b = net.socketpair()
h = go waitflush(a)
join(h)
print(net.recv(b, 10))
net.close(b)

# 10) 跨 fd 请求/应答：send_all 后立即 recv 另一个 fd —— 入口冲刷必须解锁对端
def req(ab_c: int, cd_c: int) -> None:
    net.send_all(ab_c, b"RE")          # 突发里的第一条：直发
    net.send_all(ab_c, b"Q")           # 第二条：进发送缓冲（recv 入口冲刷解锁对端）
    print(net.recv(cd_c, 3))
    net.close(ab_c)
    net.close(cd_c)

def srv(ab_s: int, cd_s: int) -> None:
    net.recv(ab_s, 3)
    net.send_all(cd_s, b"RSP")
    net.close(ab_s)
    net.close(cd_s)

ab = net.socketpair()
cd = net.socketpair()
h1 = go req(ab[0], cd[0])
h2 = go srv(ab[1], cd[1])
join(h1)
join(h2)
print("sndbuf ok")

# --- expect ---
# b'abcdefghi'
# b'hello' b'world'
# 100
# 100
# 300 True
# pingpong 50
# 1000
# b'qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq' b''
# 100000
# nb raise 1
# 8192
# True
# b'wwwwwwwwww'
# b'RSP'
# sndbuf ok
