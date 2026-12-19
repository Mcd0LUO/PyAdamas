# itertools.chain 变长（0.952）：此前恰好 2 个列表。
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
