class Counter:
    a: int
    b: int
    def __init__(self) -> None:
        self.a = 10
        self.b = 3
    def bump(self) -> None:
        self.a += 5
        self.b *= 2
        self.a -= 2
        self.b //= 2

def main() -> int:
    c: Counter = Counter()
    c.bump()
    print(c.a)
    print(c.b)
    return 0

main()
