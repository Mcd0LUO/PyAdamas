class Node:
    x: int
    kids: list[Node]
    def __init__(self, v: int) -> None:
        self.x = v
        self.kids = []
    def add(self, k: Node) -> None:
        self.kids.append(k)
    def total(self) -> int:
        s: int = self.x
        for k in self.kids:
            s += k.x
        return s

def main() -> int:
    root: Node = Node(1)
    root.add(Node(2))
    root.add(Node(3))
    print(root.total())
    return 0

main()
