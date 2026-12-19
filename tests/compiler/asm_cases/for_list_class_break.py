class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def main() -> int:
    ns: list[Node] = [Node(1), Node(2), Node(3), Node(4)]
    s: int = 0
    for n in ns:
        if n.x == 3:
            continue
        s += n.x
        if n.x > 3:
            break
    print(s)
    return 0

main()
