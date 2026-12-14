class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def main() -> int:
    ns: list[Node] = [Node(1), Node(2), Node(3)]
    total: int = 0
    for n in ns:
        total += n.x
    print(total)
    return 0

main()
