def half(x: float) -> float:
    return x / 2.0

def twice(x: float) -> float:
    return x * 2

def take(n: int, x: float) -> float:
    return x + float(n)

print(half(3.0))
print(twice(2) + 0.0)
print(take(3, 1.25))
print(half(twice(1.5)))
print(take(2, half(3.0)))
