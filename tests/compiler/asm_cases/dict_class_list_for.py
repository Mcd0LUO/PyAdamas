class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def main() -> int:
    ds: list[dict[str, Node]] = []
    d: dict[str, Node] = {}
    d["k"] = Node(2)
    ds.append(d)
    ds.append({})
    ds[1]["j"] = Node(3)
    s: int = 0
    i: int = 0
    while i < len(ds):
        for k in ds[i]:
            s += ds[i][k].x
        i += 1
    print(s)
    return 0

main()
