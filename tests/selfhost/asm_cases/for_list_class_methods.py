class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v
    def bump(self, d: int) -> int:
        self.x += d
        return self.x

def main() -> int:
    ns: list[Node] = [Node(1), Node(2)]
    for n in ns:
        n.bump(10)
    print(ns[0].x, ns[1].x)
    return 0

main()
