def f(a: int) -> int:
    x: int = a * a + a - 1
    y: int = x * x - a
    z: int = y + x
    if z > 100:
        return z - 50
    return z

print(f(3))
print(f(10))
