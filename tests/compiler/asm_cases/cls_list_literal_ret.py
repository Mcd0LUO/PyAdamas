class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def make(a: Node, b: Node) -> list[Node]:
    ns: list[Node] = [a, b]
    return ns

def main() -> int:
    p: Node = Node(1)
    q: Node = Node(2)
    xs: list[Node] = make(p, q)
    print(len(xs))
    print(xs[1].x)
    return 0

main()
