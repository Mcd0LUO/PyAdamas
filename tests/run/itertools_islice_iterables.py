# itertools.islice 接受任意可迭代（0.952）：range/str/tuple/list 都先物化。
import itertools
print(list(itertools.islice(range(10), 3)))
print(list(itertools.islice(range(10), 2, 5)))
print(list(itertools.islice("abcdef", 2)))
print(list(itertools.islice((1, 2, 3), 1, 3)))
print(list(itertools.islice([1, 2, 3, 4], 1, 3)))

# --- expect ---
# [0, 1, 2]
# [2, 3, 4]
# ['a', 'b']
# [2, 3]
# [2, 3]
