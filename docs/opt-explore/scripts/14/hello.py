def f(x: int) -> int:
    i: int = 0
    s: int = 0
    while i < x:
        s = s + i * 3
        i += 1
    return s

