def eight(a: int, b: int, c: int, d: int, e: int, f: int, g: int, h: int) -> int:
    return a + b * 2 + c * 3 + d * 4 + e * 5 + f * 6 + g * 7 + h * 8

def nine(a: int, b: int, c: int, d: int, e: int, f: int, g: int, h: int, i: int) -> int:
    return a + b + c + d + e + f + g + h + i

print(eight(1, 2, 3, 4, 5, 6, 7, 8))
print(nine(1, 2, 3, 4, 5, 6, 7, 8, 9))
x: int = 100
print(eight(x, x + 1, x + 2, x + 3, x + 4, x + 5, x + 6, x + 7))
