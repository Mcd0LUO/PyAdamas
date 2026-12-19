# net × vthread 事件驱动 poll 集（0.736）：多个 vthread 同时阻塞在不同 fd 上
# main sleep 让 8 个 worker 全部进入 recv 挂起（注册到调度器 poll 集），
# 再逐个 send 唤醒 —— 验证 poll 集多等待者/多事件混合唤醒。
import net

def worker(fd: int, out: list) -> None:
    data = net.recv(fd, 2)
    out.append(data)
    net.close(fd)

n = 8
pairs = []
outs = []
hs = []
for i in range(n):
    a, b = net.socketpair()
    pairs.append([a, b])
    outs.append([])
    hs.append(go worker(pairs[i][1], outs[i]))

# 让出，等 worker 全部阻塞在 recv（事件驱动挂起，不占 CPU 轮询）
sleep(5)
for i in range(n):
    net.send_all(pairs[i][0], b"ok")
for h in hs:
    join(h)

ok = 0
for i in range(n):
    if outs[i] and outs[i][0] == b"ok":
        ok = ok + 1
    net.close(pairs[i][0])
print(ok)
print("poll stress ok")

# --- expect ---
# 8
# poll stress ok
