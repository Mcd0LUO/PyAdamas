# pyadamas: vt-isolate
# M>1 concurrency acceptance load: across M only scalars and int channel;
# mixed channel / sleep / multiple join rounds, output independent of schedule and M count.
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

# second round: run again on the same M set (worker reuse)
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
