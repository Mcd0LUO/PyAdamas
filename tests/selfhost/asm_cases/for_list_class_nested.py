class Leaf:
    v: int
    def __init__(self, x: int) -> None:
        self.v = x

def main() -> int:
    rows: list[list[Leaf]] = []
    r0: list[Leaf] = [Leaf(1), Leaf(2)]
    r1: list[Leaf] = [Leaf(3)]
    rows.append(r0)
    rows.append(r1)
    s: int = 0
    for row in rows:
        for leaf in row:
            s += leaf.v
    print(s)
    return 0

main()
