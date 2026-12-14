def count_even(n: int) -> int:
    c: int = 0
    i: int = 0
    while i < n:
        if i < 5:
            c = c + 1
        else:
            c = c + 2
        i = i + 1
    return c

print(count_even(10))
