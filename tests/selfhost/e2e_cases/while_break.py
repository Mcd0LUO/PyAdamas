def f(n: int) -> int:
    total: int = 0
    while True:
        total += n
        n -= 1
        if n == 0:
            break
    return total

def g() -> int:
    i: int = 10
    while i < 0:
        i += 1
    return i

print(f(5))
print(g())
