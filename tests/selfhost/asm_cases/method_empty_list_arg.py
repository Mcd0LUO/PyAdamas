class Node:
    kind: str
    def __init__(self) -> None:
        self.kind = ''

class P:
    def f(self, xs: list[Node], b: bool) -> int:
        return len(xs)

def main() -> int:
    p: P = P()
    print(p.f([], False))
    n: Node = Node()
    print(p.f([n], True))
    return 0

main()
