class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def main() -> int:
    d: dict[str, Node] = {}
    d["a"] = Node(5)
    if "a" in d:
        print(d["a"].x)
    print("b" in d)
    return 0

main()
