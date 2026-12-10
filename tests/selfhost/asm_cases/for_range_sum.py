def tri(n: int) -> int:
    s: int = 0
    for i in range(n + 1):
        s = s + i
    return s

print(tri(6))
