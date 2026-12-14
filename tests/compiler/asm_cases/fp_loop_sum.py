def total(n: int) -> float:
    s: float = 0.0
    i: int = 1
    while i <= n:
        s = s + float(i) / 2.0
        i = i + 1
    return s

print(total(10))
print(total(3))
