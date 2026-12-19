def outer() -> int:
    def level1(n) -> int:
        def level2(m) -> int:
            return m * 2

        return level2(n) + 1

    return level1(20)

print(outer())

