def count_pairs(n: int) -> int:
    total: int = 0
    i: int = 0
    while i < n:
        j: int = 0
        while j < n:
            total = total + 1
            j = j + 1
        i = i + 1
    return total

print(count_pairs(4))
