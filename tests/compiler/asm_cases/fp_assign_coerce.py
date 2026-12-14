a: float = 3
print(a + 0.0)
a = 4
print(a + 0.0)
b: float = a
print(b + 0.0)
c: float = 0
print(c + 0.0)
def f(x: float) -> float:
    y: float = x
    y = y + 1
    return y
print(f(2) + 0.0)
print(f(2.5) + 0.0)
