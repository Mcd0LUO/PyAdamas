class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def nm(i: int) -> str:
    if i == 0:
        return "z"
    return "x"

def main() -> int:
    d: dict[str, Node] = {}
    d["a"] = Node(1)
    for k in d:
        print(nm(d[k].x - 1))
    return 0

main()
