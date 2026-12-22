def side(v: int) -> int:
    print("side", v)
    return v


def hot(flag: bool) -> int:
    if flag:
        x: int = side(1)
    else:
        x = side(2)
    x = 3
    return x


print(hot(True), hot(False))
