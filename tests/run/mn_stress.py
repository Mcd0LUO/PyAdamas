# M:N 压力用例（0.766）：多 worker 上 vthread + channel + sleep 混合；
# M=1 与 M>1 输出都必须是同一组确定结果（聚合值，不打印调度顺序）。
def producer(ch, n: int) -> None:
    for i in range(n):
        ch.send(i)
    ch.send(-1)


def consumer(ch, total: list[int]) -> None:
    s = 0
    while True:
        v = ch.recv()
        if v == -1:
            break
        s += v
    total[0] = s


def sleeper(ms: int, out: list[int]) -> None:
    sleep(ms)
    out[0] = out[0] + 1


total: list[int] = [0]
ch = make_chan(int, 0)
h1 = go producer(ch, 100)
h2 = go consumer(ch, total)
join(h1)
join(h2)
print("chan sum", total[0])

ok: list[int] = [0]
h0 = go sleeper(1, ok)
h1 = go sleeper(2, ok)
h2 = go sleeper(3, ok)
h3 = go sleeper(4, ok)
h4 = go sleeper(5, ok)
h5 = go sleeper(6, ok)
h6 = go sleeper(7, ok)
h7 = go sleeper(8, ok)
join(h0)
join(h1)
join(h2)
join(h3)
join(h4)
join(h5)
join(h6)
join(h7)
print("sleepers", ok[0])

acc = 0
for r in range(200):
    c = make_chan(int, 2)
    h = go producer(c, 20)
    t: list[int] = [0]
    g = go consumer(c, t)
    join(h)
    join(g)
    acc += t[0]
print("churn", acc)

# --- expect ---
# chan sum 4950
# sleepers 8
# churn 38000
