class Box:
    items: list[int]
    def __init__(self) -> None:
        self.items = []
    def total(self) -> int:
        s: int = 0
        i: int = 0
        while i < len(self.items):
            s += self.items[i]
            i += 1
        return s

def main() -> int:
    b: Box = Box()
    b.items.append(3)
    b.items.append(4)
    b.items.append(5)
    print(b.total())
    return 0

main()
