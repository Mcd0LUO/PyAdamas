# itertools.islice accepts arbitrary iterables : range/str/tuple/list are all materialized first.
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
