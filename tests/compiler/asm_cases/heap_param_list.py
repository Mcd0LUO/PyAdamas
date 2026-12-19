def total(xs: list[int]) -> int:
    t: int = 0
    i: int = 0
    while i < len(xs):
        t += xs[i]
        i += 1
    return t

l: list[int] = [1, 2, 3]
print(total(l))
print(total([4, 5]))
