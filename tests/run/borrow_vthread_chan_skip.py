# Read-only borrow slot refinement: vthread/chan conservatively skipped; shared containers mutated across vthreads
# and chan send/recv taking over references. Behavior is the same with the flag on/off (non-CPython syntax).

def worker(xs: list[str], ch) -> None:
    for i in range(100):
        s = xs[0]
        ch.send(len(s))
    xs.append("w")

def vt_main() -> int:
    xs: list[str] = ["vt"]
    ch = make_chan(int, 0)
    h = go worker(xs, ch)
    total = 0
    for i in range(100):
        total += ch.recv()
    join(h)
    return total + len(xs)

def borrow_local_vt(n: int) -> int:
    xs: list[str] = ["local", "borrow"]
    ch = make_chan(int, 0)
    h = go worker(xs, ch)
    total = 0
    for i in range(n):
        total += ch.recv()
    join(h)
    return total + len(xs)

print(vt_main())
print(borrow_local_vt(100))

# --- expect ---
# 202
# 503
