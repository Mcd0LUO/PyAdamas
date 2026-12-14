# R60 T-COV B04：itertools 原生成员 chain/islice（stage0 import_native_iter.cpp）。
# 结果用 list() 包一层（pyadamas 的 itertools 返回 list；CPython 是迭代器）。
import itertools

a: list[int] = [1, 2, 3]
b: list[int] = [4, 5]
c: list[int] = list(itertools.chain(a, b))
print(len(c))
print(c[0], c[2], c[4])
d: list[int] = list(itertools.chain(c, a, b))
print(len(d))
s: list[int] = list(itertools.islice(a, 1, 3))
print(len(s), s[0], s[1])
t: list[int] = list(itertools.islice(a, 2))
print(len(t), t[0], t[1])
print(list(itertools.chain([7], [8])))

# --- expect ---
# 5
# 1 3 4
# 10
# 2 2 3
# 2 1 2
# [7, 8]
