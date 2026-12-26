# pyadamas: vt-isolate
# P2 deterministic isolation workload: only scalars and int channels cross M, to validate "isolated heap + concurrency".
# 8 workers each compute a segment of the integer sum and return it via a buffered int channel; output is independent of scheduling order.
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
