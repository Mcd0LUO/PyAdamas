# itertools.zip_longest(fillvalue=N)（0.955）：短序列补自定义整数（默认 None）。
import itertools

print(list(itertools.zip_longest([1, 2], [3], fillvalue=-1)))
print(list(itertools.zip_longest([1], [2, 3], fillvalue=9)))
print(list(itertools.zip_longest([1, 2], [3])))

# --- expect ---
# [(1, 3), (2, -1)]
# [(1, 9), (2, 3)]
# [(1, 3), (2, None)]
