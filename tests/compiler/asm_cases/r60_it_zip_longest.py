# itertools.zip_longest (fillvalue= keyword + Optional element printing).
import itertools

z = list(itertools.zip_longest([1, 2], [3], fillvalue=-1))
print(len(z), z[0][0], z[0][1], z[1][0], z[1][1])
print(list(itertools.zip_longest([1, 2], [3])))
u = list(itertools.zip_longest([1], [2, 3], fillvalue=9))
print(len(u), u[0][0], u[1][0], u[1][1])
print(list(itertools.zip_longest([1], [2])))

# --- expect ---
# 2 1 3 2 -1
# [(1, 3), (2, None)]
# 2 1 9 3
# [(1, 2)]
