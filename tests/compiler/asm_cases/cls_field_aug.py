class C:
    x: int
    def __init__(self) -> None:
        self.x = 1
    def inc(self) -> None:
        self.x += 1

def main() -> int:
    c: C = C()
    c.inc()
    print(c.x)
    return 0

main()
