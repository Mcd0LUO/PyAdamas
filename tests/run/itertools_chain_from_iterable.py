# itertools.chain.from_iterable: flatten an iterable of iterables.
import itertools

print(list(itertools.chain.from_iterable([[1, 2], [3]])))
print(list(itertools.chain.from_iterable([(4, 5), (6,)])))
print(list(itertools.chain.from_iterable([range(2), range(3, 5)])))
print(list(itertools.chain.from_iterable([])))
print(list(itertools.chain.from_iterable([[1], [], [2, 3]])))

# --- expect ---
# [1, 2, 3]
# [4, 5, 6]
# [0, 1, 3, 4]
# []
# [1, 2, 3]
