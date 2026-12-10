def check(a: int, b: int, c: int) -> int:
    if a > 0 and b > 0 and c > 0:
        return 1
    if a < 0 or b < 0 or c < 0:
        return 2
    if not a == 0:
        return 3
    return 4

print(check(1, 2, 3))
print(check(1, 2, -3))
print(check(1, 0, 0))
print(check(0, 2, 3))
