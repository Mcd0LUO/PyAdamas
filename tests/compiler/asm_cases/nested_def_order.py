def first(x: int) -> int:
    return x + 1


def second(x: int) -> int:
    def inner(y: int) -> int:
        return y * 3

    return inner(x) + 1


def third(x: int) -> int:
    return x - 1


print(first(1), second(2), third(3))