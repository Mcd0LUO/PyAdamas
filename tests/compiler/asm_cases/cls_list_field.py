class Node:
    kids: list[Node]
    name: str
    def __init__(self, nm: str) -> None:
        self.kids = []
        self.name = nm

def count(n: Node) -> int:
    return len(n.kids)

def main() -> int:
    a: Node = Node("a")
    b: Node = Node("b")
    a.kids.append(b)
    print(len(a.kids))
    print(a.kids[0].name)
    print(count(a))
    return 0

main()
