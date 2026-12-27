# pyadamas: vt-isolate
# P2 isolation mode positive case (0.860): go passes only scalars and channels pass only scalars -> compiles and output is deterministic.
def spin(a: int, b: int) -> None:
    print(a + b)

h = go spin(2, 3)
join(h)

def producer(ch, n: int) -> None:
    s = 0
    for i in range(n):
        s += i
    ch.send(s)

ch = make_chan(int, 0)
h2 = go producer(ch, 10)
print(ch.recv())
join(h2)

# --- expect ---
# 5
# 45
