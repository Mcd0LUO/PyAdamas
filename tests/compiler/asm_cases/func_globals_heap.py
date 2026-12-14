s: str = "g"
l: list[int] = [1, 2, 3]
def f() -> int:
    print(s, len(l))
    return len(l) + len(s)
def g2(x: int) -> int:
    return x + len(s)
print(f(), g2(5))
