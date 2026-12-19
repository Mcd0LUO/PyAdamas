def add(a: int, b: int) -> int:
    return a + b

def sq(x: int) -> int:
    return x * x

def poly(x: int) -> int:
    return sq(add(x, 1)) + 2 * x

print(poly(3))
print(poly(-2))
