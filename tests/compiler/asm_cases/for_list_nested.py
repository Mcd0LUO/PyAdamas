def grid_sum(rows: list[int], n: int) -> int:
    total: int = 0
    for v in rows:
        for k in range(n):
            total += v
    return total

print(grid_sum([1, 2], 3))
