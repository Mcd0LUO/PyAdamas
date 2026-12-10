# net_mt_stream.py —— M>1 发送聚合（每 vthread 私有缓冲）的数据完整性：
# 流水型 sender 连续 send_all，receiver 必须逐条收到完整、顺序、内容正确的
# 数据；覆盖「聚合满冲刷」「vthread 退出前冲刷」「close 前冲刷」三条路径。
# 与 net_sndbuf.py（语义/边界）互补：这里压的是吞吐形态下的批量正确性。
# R22 复核：R21 记录的「基线运行期 M=3/8 确定性挂死」不是运行期缺陷，而是本用例
# 第 3 段的顺序错误：先 join(sender) 再 recv。sender 需要把 100KB 写进 socketpair，
# 而主线程在 join 上等待、没人读 → 内核发送缓冲（wmem_default=208KB，按 skb 记账
# 1000B/条 实际只容得下 ~94 条）写满后 sender 阻塞在 VT_WAIT_FD/POLLOUT，主线程
# 阻塞在 VT_WAIT_JOIN，两边互等 = 用例自身死锁。先 recv 到 EOF 再 join 即可；
# R21 的 M>1 发送聚合只是因为单次 send 更大、skb 开销更低而掩盖了它（关掉
# PYADAMAS_NET_SNDBUF=0 或在 R20 运行期上必现）。详见
# docs/arch/61-r22-mt-hang-rootcause.md。
import net

# 1) 4KB 交替内容：跨聚合缓冲的边界（256KB 缓冲每 64 条满一次）
def sender(fd: int, n: int) -> None:
    pa = b"a" * 4096
    pb = b"b" * 4096
    for i in range(n):
        if i % 2 == 0:
            net.send_all(fd, pa)
        else:
            net.send_all(fd, pb)
    net.close(fd)


def recver(fd: int, n: int) -> None:
    pa = b"a" * 4096
    pb = b"b" * 4096
    ok = 0
    bad = 0
    for i in range(n):
        buf = b""
        while len(buf) < 4096:
            d = net.recv(fd, 4096 - len(buf))
            if len(d) == 0:
                break
            buf += d
        want = pa if i % 2 == 0 else pb
        if buf == want:
            ok += 1
        else:
            bad += 1
    print("stream ok", ok, "bad", bad)
    net.close(fd)


a, b = net.socketpair()
h1 = go sender(a, 300)
h2 = go recver(b, 300)
join(h1)
join(h2)

# 2) 变长短消息突发：聚合后按边界重放，不丢不串
def sender2(fd: int) -> None:
    for i in range(300):
        n = 1 + (i * 7) % 200
        net.send_all(fd, b"c" * n)
    net.close(fd)


def recver2(fd: int) -> None:
    want = 0
    for i in range(300):
        want += 1 + (i * 7) % 200
    got = 0
    while got < want:
        d = net.recv(fd, 8192)
        if len(d) == 0:
            break
        got += len(d)
    print("small total", got, "want", want)
    net.close(fd)


a, b = net.socketpair()
h1 = go sender2(a)
h2 = go recver2(b)
join(h1)
join(h2)

# 3) 连续发送后立刻 close：退出/close 前的阻塞冲刷保证数据全到 + EOF
def sender3(fd: int) -> None:
    for i in range(100):
        net.send_all(fd, b"d" * 1000)
    net.close(fd)


a, b = net.socketpair()
h = go sender3(a)
# 必须先读到 EOF 再 join：sender 的 100KB 超过 socketpair 内核发送缓冲容量，
# 主线程不读会让 sender 永远等 POLLOUT，而 join 又在等 sender 结束 → 死锁。
n = 0
while True:
    d = net.recv(b, 65536)
    if len(d) == 0:
        break
    n += len(d)
print("close flush", n)
join(h)
net.close(b)

# --- expect ---
# stream ok 300 bad 0
# small total 29450 want 29450
# close flush 100000
