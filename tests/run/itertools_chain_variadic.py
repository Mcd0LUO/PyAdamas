# itertools.chain with variadic args: previously exactly 2 lists.
import itertools

print(list(itertools.chain([1], [2], [3, 4])))
print(list(itertools.chain([1, 2], [3])))
print(list(itertools.chain([], [], [])))
print(list(itertools.chain([1], [2], [3], [4], [5])))

# --- expect ---
# [1, 2, 3, 4]
# [1, 2, 3]
# []
# [1, 2, 3, 4, 5]
