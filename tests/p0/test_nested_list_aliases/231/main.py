
def mutate(rows: list[list[object]]) -> None:
    rows[0].append(2.5)
    rows[0][0] = 3.5
rows: list[list[float]] = [[1.5]]
mutate(rows)
print(rows[0])

# --- expect ---
# [3.5, 2.5]
