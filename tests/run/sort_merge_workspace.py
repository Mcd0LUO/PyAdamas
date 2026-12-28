# Cross the insertion/merge threshold and the last pooled scratch class.
# Repeat in reverse size order to exercise reuse of rounded capacities.
def check(n: int) -> None:
    values: list[int] = []
    for i in range(n):
        values.append((i * 37) % n)
    ordered = sorted(values)
    assert values[1] == 37
    values.sort()
    for i in range(n):
        assert ordered[i] == i
        assert values[i] == i

for size in [63, 64, 65, 2047, 2048, 2049, 2048, 2047, 65, 64, 63]:
    check(size)
print("ok")

# --- expect ---
# ok
