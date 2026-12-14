class A:
    x: int
    def __init__(self, v: int) -> None:
        self.x = v

def main() -> int:
    t: tuple[int, A, str] = (1, A(2), "z")
    print(t[0], t[1].x, t[2])
    return 0

main()
