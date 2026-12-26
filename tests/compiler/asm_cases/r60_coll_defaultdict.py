# collections.defaultdict (factory + initial dict + default read).
from collections import defaultdict

d: dict[str, int] = defaultdict(int)
print(d['a'])
d['a'] = d['a'] + 1
print(d['a'], len(d))
print(d['b'], len(d))

s = defaultdict(str)
print(s['k'] == '', len(s))
l = defaultdict(list)
print(len(l['v']), len(l))

base = {"x": 10}
g = defaultdict(int, base)
print(g['x'], g['y'], len(g))

# --- expect ---
# 0
# 1 1
# 0 2
# True 1
# 0 1
# 10 0 2
