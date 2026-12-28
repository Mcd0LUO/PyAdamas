# Cover complete SIMD groups, scalar tails and signed extrema in the last lane.
def check(n: int) -> None:
    values: list[int] = []
    for i in range(n):
        values.append(i - 20)
    values.append(-1000)
    values.append(1000)
    assert min(values) == -1000
    assert max(values) == 1000
    assert sum(values, 7) == n * (n - 1) // 2 - 20 * n + 7

for size in [0, 1, 2, 3, 5, 6, 7, 13, 14, 15, 29, 30, 31, 257]:
    check(size)
print("ok")

# --- expect ---
# ok
