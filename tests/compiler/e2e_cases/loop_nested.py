def table_sum(n: int) -> int:
    i: int = 1
    s: int = 0
    while i <= n:
        j: int = 1
        while j <= n:
            s += i * j
            j += 1
        i += 1
    return s

print(table_sum(3))
print(table_sum(5))
