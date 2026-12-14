def main() -> int:
    a = 3
    b = 7
    def add() -> int:
        return a + b
    return add()
print(main())
