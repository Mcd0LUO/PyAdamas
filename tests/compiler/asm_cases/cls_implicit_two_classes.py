class P:
    def __init__(self) -> None:
        self.px = 1

class Q:
    def __init__(self) -> None:
        self.qy = 2

def use(p: P, q: Q) -> int:
    return p.px + q.qy

p: P = P()
q: Q = Q()
print(use(p, q))
