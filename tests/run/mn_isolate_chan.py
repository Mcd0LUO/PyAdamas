# pyadamas: vt-isolate
# P2（0.891）：去 GIL 验收负载——跨 M 只传标量与 int channel；
# 混合 channel / sleep / 多轮 join，输出与调度顺序、M 数无关。
def worker(ch, w: int, n: int) -> None:
    s = 0
    for k in range(n):
        s += (w + k) % 13
    ch.send(s)
    sleep(1)
    ch.send(s + 1)


N = 8
ch = make_chan(int, N * 2)
hs = []
for w in range(N):
    hs.append(go worker(ch, w, 5000))
for h in hs:
    join(h)

total = 0
for _ in range(N * 2):
    total += ch.recv()
print(total)

# 第二轮：同一批 M 上再跑一次（worker 复用）
hs2 = []
for w in range(N):
    hs2.append(go worker(ch, w, 3000))
for h in hs2:
    join(h)
sup = 0
for _ in range(N * 2):
    sup += ch.recv()
print(sup)

# --- expect ---
# 480058
# 288068
