def hot(flag: bool, n: int) -> int:
    if flag:
        x: int = n + 1
    else:
        x = n + 2
    y: int = x
    x = 3
    return y + x


print(hot(True, 10), hot(False, 10))
