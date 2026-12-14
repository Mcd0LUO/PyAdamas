class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def main() -> int:
    d: dict[str, Node] = {"a": Node(1), "b": Node(2)}
    print(len(d))
    print(d["a"].x + d["b"].x)
    return 0

main()
