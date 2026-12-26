# itertools native members chain/islice.
# results wrapped in list() (pyadamas itertools returns list; CPython returns iterators).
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
# 1 3 5
# 10
# 2 2 3
# 2 1 2
# [7, 8]
