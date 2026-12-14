class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def main() -> int:
    ns: list[Node] = [Node(1), Node(2)]
    n: Node = ns.pop()
    print(n.x)
    ns.insert(0, Node(9))
    print(ns[0].x, ns[1].x)
    return 0

main()
