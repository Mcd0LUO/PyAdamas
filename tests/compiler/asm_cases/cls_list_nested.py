class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def build() -> list[list[Node]]:
    a: list[Node] = [Node(1)]
    b: list[Node] = [Node(2), Node(3)]
    rows: list[list[Node]] = [a, b]
    return rows

def main() -> int:
    rows: list[list[Node]] = build()
    print(len(rows))
    print(len(rows[1]))
    print(rows[0][0].x)
    return 0

main()
