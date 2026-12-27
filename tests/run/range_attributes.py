# range.start/stop/step attributes : typecheck previously reported has no attribute.
r = range(1, 10, 2)
print(r.start, r.stop, r.step)
print(list(r))
q = range(5)
print(q.start, q.stop, q.step)

# --- expect ---
# 1 10 2
# [1, 3, 5, 7, 9]
# 0 5 1
