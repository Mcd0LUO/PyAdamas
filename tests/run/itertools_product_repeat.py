# itertools.product(..., repeat=N) : keyword argument was previously always rejected.
import itertools

print(list(itertools.product([1, 2], repeat=2)))
print(list(itertools.product([1], [2], repeat=2)))
print(list(itertools.product(repeat=3)))
print(list(itertools.product([0, 1], repeat=1)))
print(list(itertools.product([1, 2], [3], repeat=0)))

# --- expect ---
# [(1, 1), (1, 2), (2, 1), (2, 2)]
# [(1, 2, 1, 2)]
# [()]
# [(0,), (1,)]
# [()]
