import writerlib
rows: list[list[float]] = [[1.5]]
writerlib.mutate(rows)
print(rows[0])

# --- expect ---
# [3.5, 2.5]
