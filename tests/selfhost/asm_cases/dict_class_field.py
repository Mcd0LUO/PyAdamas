class Node:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

class Reg:
    tab: dict[str, Node]
    def __init__(self) -> None:
        self.tab = {}
    def add(self, k: str, v: Node) -> None:
        self.tab[k] = v
    def get(self, k: str) -> Node:
        return self.tab[k]

def main() -> int:
    r: Reg = Reg()
    r.add("x", Node(8))
    print(r.get("x").x)
    if "x" in r.tab:
        print(len(r.tab))
    return 0

main()
