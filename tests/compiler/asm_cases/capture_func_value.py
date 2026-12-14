def main() -> int:
    def dbl(x: int) -> int:
        return x * 2
    def quad(x: int) -> int:
        return dbl(dbl(x))
    return quad(3)
print(main())
