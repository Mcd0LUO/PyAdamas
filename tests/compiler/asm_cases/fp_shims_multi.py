def f1(a: float) -> float:
    return a + 0.5

def f2(a: int, b: float) -> float:
    return float(a) + b

def f3(a: float, b: int) -> int:
    return int(a) + b

def f4(a: bool, b: float) -> bool:
    return a and b > 0.0

print(f1(1.5))
print(f2(2, 3.5))
print(f3(4.5, 2))
print(f4(True, 1.5))
