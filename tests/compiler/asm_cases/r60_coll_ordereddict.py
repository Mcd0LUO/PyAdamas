# collections.OrderedDict (empty/dict/pairs constructors).
from collections import OrderedDict

o = OrderedDict()
print(len(o))

p = OrderedDict([("a", 1), ("b", 2)])
print(p["a"], p["b"], len(p))
src = {"x": 9, "y": 8}
q = OrderedDict(src)
print(sorted(q.items()))
r = OrderedDict([])
print(len(r))
s = OrderedDict([("k", 1)])
print(s["k"], len(s))

# --- expect ---
# 0
# 1 2 2
# [('x', 9), ('y', 8)]
# 0
# 1 1
