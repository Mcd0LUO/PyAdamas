# R60 T-COV B04：itertools product/repeat/accumulate（含 repeat= 关键字）。
import itertools

p: list[tuple[int, int]] = list(itertools.product([1, 2], [3, 4]))
print(len(p))
print(p[0][0], p[0][1], p[3][0], p[3][1])
q: list[tuple[int, int, int]] = list(itertools.product([1], [2], [3]))
print(len(q), q[0][0], q[0][2])
r: list[int] = list(itertools.repeat(7, 3))
print(len(r), r[0], r[2])
acc: list[int] = list(itertools.accumulate([1, 2, 3, 4]))
print(len(acc), acc[0], acc[3])
print(list(itertools.product([], [1])))
print(len(list(itertools.product())))

# --- expect ---
# 4
# 1 3 2 4
# 1 1 3
# 3 7 7
# 4 1 10
# []
# 1
