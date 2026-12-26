# buffer as a class field (S2): the annotation `buf: buffer` must resolve to the buffer type,
# otherwise field reads yield unknown and subscript writes take the list path -> segfault.
class W:
    buf: buffer
    def __init__(self, n: int) -> None:
        self.buf = buffer(n)
    def set(self, i: int, v: float) -> None:
        self.buf[i] = v
    def get(self, i: int) -> float:
        return self.buf[i]


w: W = W(10)
w.buf[2] = 1.5
print(len(w.buf), w.buf[2])

# across statements + across functions
w.set(3, 2.5)
print(w.get(3))

# across objects
v: W = W(4)
v.buf[0] = 9.5
print(len(v.buf), v.buf[0], w.buf[2])

# pass out then read
def total_second(x: W) -> float:
    return x.buf[2]


print(total_second(w))

# --- expect ---
# 10 1.5
# 2.5
# 4 9.5 1.5
# 1.5
