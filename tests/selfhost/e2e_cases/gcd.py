def gcd(a: int, b: int) -> int:
    x: int = a
    y: int = b
    while y != 0:
        t: int = y
        y = x % y
        x = t
    return x

print(gcd(48, 18))
print(gcd(17, 5))
print(gcd(100, 75))
