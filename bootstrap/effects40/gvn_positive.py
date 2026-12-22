def callee() -> int:
    return 7


def hot(n: int) -> int:
    a: int = n + 1
    first: int = a
    b: int = callee()
    return first + a + b


print(hot(5))
