class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def main() -> int:
    ns: list[Node] = [Node(1), Node(2)]
    s: int = 0
    for n in ns:
        s += n.x
    else:
        s += 10
    print(s)
    return 0

main()
