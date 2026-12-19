class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def count(d: dict[str, Node]) -> int:
    return len(d)

def main() -> int:
    n: Node = Node(1)
    print(n.x)
    return 0

main()
