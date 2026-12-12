# R60 T-COV B04：collections.Counter（str/list/tuple 实参 + most_common）。
import collections

c = collections.Counter('aab')
print(sorted(c.items()))
print(c.most_common(1))
n = collections.Counter([1, 2, 2, 3])
print(sorted(n.items()))
print(n.most_common(2))
t = collections.Counter((7, 7, 8))
print(sorted(t.items()))
print(len(collections.Counter('')))
print(len(collections.Counter([])))
print(c['a'], c.get('zzz', 0))

# --- expect ---
# [('a', 2), ('b', 1)]
# [('a', 2)]
# [(1, 1), (2, 2), (3, 1)]
# [(2, 2), (1, 1)]
# [(7, 2), (8, 1)]
# 0
# 0
# 2 0
