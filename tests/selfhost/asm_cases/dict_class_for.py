class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def total(d: dict[str, Node]) -> int:
    s: int = 0
    for k in d:
        s += d[k].x
    return s

def main() -> int:
    d: dict[str, Node] = {}
    d["a"] = Node(1)
    d["b"] = Node(2)
    print(total(d))
    return 0

main()
