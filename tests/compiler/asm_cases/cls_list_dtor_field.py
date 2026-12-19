class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

class Holder:
    kids: list[Node]
    tag: str
    def __init__(self, t: str) -> None:
        self.kids = []
        self.tag = t
    def add(self, n: Node) -> None:
        self.kids.append(n)

def main() -> int:
    h: Holder = Holder("h")
    h.add(Node(9))
    print(len(h.kids))
    print(h.kids[0].x)
    print(h.tag)
    return 0

main()
