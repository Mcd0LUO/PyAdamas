def mix() -> int:
    a: int = 17
    b: int = 5
    r: int = 0
    r = r + a + b
    r = r - 2
    r = r * 3
    r = r // 4
    r = r % 100
    return r

print(mix())
print(7 + 8 * 9)
print((7 + 8) * 9)
print(100 // 7)
print(100 % 7)
