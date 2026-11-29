# pyadamas: vt-isolate
# P2 判定性隔离负载（0.863）：跨 M 只传标量与 int channel，用来验收「隔离堆 + 去 GIL」。
# 8 个 worker 各算一段整数和，结果经 buffered int channel 回传；输出与调度顺序无关。
def worker(ch, w: int, n: int) -> None:
    s = 0
    for k in range(n):
        s += (w + k) % 13
    ch.send(s)


N = 8
ch = make_chan(int, N)
hs = []
for w in range(N):
    hs.append(go worker(ch, w, 20000))
for h in hs:
    join(h)

total = 0
for _ in range(N):
    total += ch.recv()
print(total)

# --- expect ---
# 960000
