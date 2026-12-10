# bench_netlat.py —— pp ping-pong RTT 采样（唤醒延迟分布）
#
# 口径：1 对 socketpair、两个 vthread 严格 ping-pong；客户端逐轮用
# perf_counter_ns 量「send_all 进入 → recv 返回」的 RTT，先跑 WARMUP 轮丢掉
# 预热样本，再收 ROUNDS 个样本，排序后打印分位数（整数 ns，无浮点）。
# 每次进程启动只测一个 (M, NO_GIL, SPIN) 组合 —— 由驱动脚本 stress.py 汇总。
# 注意：驱动侧的信号解析与 bench_netio.py 相同（每行 "键 值"）。
import net
import os
import time


def env_int(name: str, dflt: int) -> int:
    v = os.getenv(name)
    if v is None:
        return dflt
    return int(v)


def pp_server(fd: int, rounds: int, size: int) -> None:
    for i in range(rounds):
        d = net.recv(fd, size)
        net.send_all(fd, d)


def pp_client(fd: int, rounds: int, size: int, buf: bytes, samples: list) -> None:
    for i in range(rounds):
        t0 = time.perf_counter_ns()
        net.send_all(fd, buf)
        d = net.recv(fd, size)
        t1 = time.perf_counter_ns()
        samples.append(t1 - t0)


ROUNDS = env_int("NIO_ROUNDS", 3000)
SIZE = env_int("NIO_SIZE", 8)
WARMUP = env_int("NIO_WARMUP", 300)

buf = b"x" * SIZE
raw = []
ab = net.socketpair()
t0 = time.perf_counter_ns()
h1 = go pp_server(ab[1], WARMUP + ROUNDS, SIZE)
h2 = go pp_client(ab[0], WARMUP + ROUNDS, SIZE, buf, raw)
join(h1)
join(h2)
t1 = time.perf_counter_ns()
net.close(ab[0])
net.close(ab[1])

s = []
for i in range(WARMUP, WARMUP + ROUNDS):
    s.append(raw[i])
s.sort()
n = len(s)

print("kind pp")
print("ops", n)
print("ns", t1 - t0)
print("min", s[0])
print("p50", s[n * 50 // 100])
print("p90", s[n * 90 // 100])
print("p99", s[n * 99 // 100])
print("p999", s[n * 999 // 1000])
print("max", s[n - 1])
print("sum", 0)
