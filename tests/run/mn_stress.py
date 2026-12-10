# M:N 压力用例（0.766；0.899 改为隔离语义：跨 M 只传标量与标量 channel）。
# M=1 与 M>1 输出都必须是同一组确定结果（聚合值，不打印调度顺序）。
# 注意：M>1 一律是并发模式（无 GIL），跨 M 共享可变堆对象是数据竞争；结果一律经 channel 回传。
def producer(ch, n: int) -> None:
    for i in range(n):
        ch.send(i)
    ch.send(-1)


def consumer(ch, res) -> None:
    s = 0
    while True:
        v = ch.recv()
        if v == -1:
            break
        s += v
    res.send(s)


def sleeper(ms: int, ch) -> None:
    sleep(ms)
    ch.send(1)


# 1) 标量 channel 聚合
ch = make_chan(int, 0)
res = make_chan(int, 1)
h1 = go producer(ch, 100)
h2 = go consumer(ch, res)
join(h1)
join(h2)
print("chan sum", res.recv())

# 2) 8 个 sleeper：各自经 channel 回报，主线程求和
done = make_chan(int, 8)
hs = []
for k in range(8):
    hs.append(go sleeper(k + 1, done))
n = 0
for k in range(8):
    n += done.recv()
for h in hs:
    join(h)
print("sleepers", n)

# 3) 200 轮 producer/consumer churn
acc = 0
for r in range(200):
    c = make_chan(int, 2)
    t = make_chan(int, 1)
    hp = go producer(c, 20)
    hc = go consumer(c, t)
    join(hp)
    join(hc)
    acc += t.recv()
print("churn", acc)

# --- expect ---
# chan sum 4950
# sleepers 8
# churn 38000
