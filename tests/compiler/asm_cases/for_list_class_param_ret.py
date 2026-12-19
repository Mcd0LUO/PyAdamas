class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def mk() -> list[Node]:
    return [Node(5), Node(6)]

def total(ns: list[Node]) -> int:
    s: int = 0
    for n in ns:
        s += n.x
    return s

def main() -> int:
    ns: list[Node] = mk()
    print(total(ns))
    ns[0] = Node(7)
    print(ns[0].x, ns[1].x)
    return 0

main()
