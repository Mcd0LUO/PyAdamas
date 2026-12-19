def f(a: float, b: float) -> float:
    c: float = a + b
    d: float = a - b
    e: float = a * b
    g: float = a / b
    return c + d + e + g

print(f(1.5, 2.5))
print(f(10.0, 4.0))
print(f(0.5, 0.25))
