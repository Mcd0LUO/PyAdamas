class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def main() -> int:
    ns: list[Node] = []
    i: int = 0
    while i < 4:
        ns.append(Node(i))
        i += 1
    s: int = 0
    for n in ns:
        s += n.x * 2
    print(s)
    return 0

main()
