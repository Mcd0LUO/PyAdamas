class R:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def f() -> tuple[list[R], list[int], int]:
    a: list[R] = []
    b: list[int] = []
    return (a, b, 7)

def main() -> int:
    r: tuple[list[R], list[int], int] = f()
    b: list[int] = r[1]
    r0: R = R(1)
    print(len(b))
    print(r[2])
    return 0

main()
