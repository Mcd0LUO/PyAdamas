def score(a: bool, b: int) -> int:
    x: int = a
    y: int = a + b
    z: int = b + a
    b += a
    q: int = a and b
    r: int = a or b
    w: int = 7 if a else 1
    return x + y + z + q + r + w

print(score(True, 2))
print(score(False, 3))
print(True + True, -True, ~1)
print(True == 1, False != 0)
x: bool = 1 < 2
print(x)
