def callee() -> int:
    return 7


def hot(n: int, flag: bool) -> int:
    a: int = n + 1
    first: int = a
    b: int = callee()
    if flag:
        return first + a + b
    return first + b


print(hot(5, True))
