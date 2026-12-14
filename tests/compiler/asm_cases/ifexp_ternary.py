def pick(c: bool) -> int:
    return 7 if c else 1

def show(c: bool) -> int:
    x: int = 1 if c else 2
    y: int = x * 2 + (3 if c else 4)
    return x + y

def absv(v: int) -> int:
    return v if v >= 0 else -v

print(pick(True), pick(False))
print(show(True), show(False))
print(absv(-5), absv(0), absv(9))
a: bool = True
print(1 if a and not a else 2)
