# itertools.zip_longest(fillvalue=N) : pad shorter sequences with a custom integer (default None).
import itertools

print(list(itertools.zip_longest([1, 2], [3], fillvalue=-1)))
print(list(itertools.zip_longest([1], [2, 3], fillvalue=9)))
print(list(itertools.zip_longest([1, 2], [3])))

# --- expect ---
# [(1, 3), (2, -1)]
# [(1, 2), (9, 3)]
# [(1, 3), (2, None)]
