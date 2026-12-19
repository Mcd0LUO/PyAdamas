class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def main() -> int:
    xs: list[Node] = [Node(1), Node(2)]
    xs[0] = Node(7)
    print(xs[0].x)
    print(xs[1].x)
    return 0

main()
