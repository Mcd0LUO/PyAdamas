class ANode:
    a: int
    b: int
    c: int

    def __init__(self, a: int, b: int, c: int) -> None:
        self.a = a
        self.b = b
        self.c = c


def c3(n: int) -> int:
    nodes: list[ANode] = []
    i = 0
    while i < n:
        nodes.append(ANode(i, i * 3 + 1, i * 7 + 2))
        i += 1
    s = 0
    for p in nodes:
        s += p.a ^ p.b ^ p.c
    return s


def c5(n: int) -> int:
    arr: list[int] = []
    i = 0
    while i < n:
        arr.append(i * 2654435761)
        i += 1
    s = 0
    for v in arr:
        s += v
    return s


def c6(n: int) -> int:
    m: dict[int, int] = {}
    i = 0
    while i < n:
        k = i * 2654435761
        m[k] = i * 3 + 1
        i += 1
    s = 0
    i = 0
    while i < n:
        k = i * 2654435761
        s += m[k]
        i += 1
    return s
