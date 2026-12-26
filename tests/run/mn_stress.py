# M:N stress case (isolation semantics: across M only scalars and scalar channels are passed).
# M=1 and M>1 must output the same deterministic results (aggregates, no scheduling order printed).
# Note: M>1 is always concurrent mode (no GIL), sharing mutable heap objects across M is a data race; results always return via channel.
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


# 1) scalar channel aggregation
ch = make_chan(int, 0)
res = make_chan(int, 1)
h1 = go producer(ch, 100)
h2 = go consumer(ch, res)
join(h1)
join(h2)
print("chan sum", res.recv())

# 2) 8 sleepers: each reports via channel, main sums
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

# 3) 200 rounds of producer/consumer churn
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
