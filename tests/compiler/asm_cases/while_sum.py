def sum_to(n: int) -> int:
    s: int = 0
    i: int = 1
    while i <= n:
        s = s + i
        i = i + 1
    return s

print(sum_to(10))
