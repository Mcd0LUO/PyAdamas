def count_odd_below(n: int) -> int:
    i: int = 0
    c: int = 0
    while i < n:
        i += 1
        if i % 2 == 0:
            continue
        c += 1
        if c == 5:
            break
    return c

print(count_odd_below(100))
print(count_odd_below(4))
