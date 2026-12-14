def ops(x: int) -> int:
    r: int = x
    r += 10
    r -= 3
    r *= 2
    r //= 5
    r %= 100
    return r

print(ops(7))
print(ops(0))
print(ops(-4))
