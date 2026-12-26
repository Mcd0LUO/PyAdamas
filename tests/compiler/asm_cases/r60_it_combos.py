# itertools permutations/combinations family (variadic tuple results + printing).
import itertools

p: list[tuple[int, ...]] = list(itertools.permutations([1, 2, 3], 2))
print(len(p), p[0][0], p[0][1])
c: list[tuple[int, ...]] = list(itertools.combinations([1, 2, 3, 4], 2))
print(len(c), c[0][0], c[5][1])
w: list[tuple[int, ...]] = list(itertools.combinations_with_replacement([1, 2], 2))
print(len(w))
print(list(itertools.permutations([1, 2])))
print(list(itertools.combinations([1, 2], 3)))
print(len(list(itertools.permutations([1, 2, 3]))))

# --- expect ---
# 6 1 2
# 6 1 4
# 3
# [(1, 2), (2, 1)]
# []
# 6
