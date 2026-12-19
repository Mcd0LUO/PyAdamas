class A:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def sum2(t: tuple[A, A]) -> int:
    return t[0].x + t[1].x

def main() -> int:
    print(sum2((A(3), A(4))))
    return 0

main()
