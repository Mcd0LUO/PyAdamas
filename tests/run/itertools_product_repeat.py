# itertools.product(..., repeat=N)（0.952）：此前关键字一律被拒。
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
