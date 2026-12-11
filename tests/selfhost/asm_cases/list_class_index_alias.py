class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def main() -> int:
    a: Node = Node(1)
    ns: list[Node] = [a, a]
    ns[1] = ns[0]
    a.x = 7
    print(ns[0].x, ns[1].x)
    return 0

main()
