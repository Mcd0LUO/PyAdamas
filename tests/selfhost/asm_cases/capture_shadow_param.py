def main() -> int:
    a: int = 1
    b: int = 2
    def make(a: int) -> int:
        return a + b
    return make(5) + a
print(main())
