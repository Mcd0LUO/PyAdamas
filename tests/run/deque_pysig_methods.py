# collections.deque native class method table comparison (same-shape CPython 3.14 script)
# Known difference: PA's maxlen is -1 when unbounded (CPython uses None), aligned with a compatible check.
# The constructor stays in src/typecheck/builtin_sigs (pysig defaults/static types cannot express it equivalently, see cookbook).
from collections import deque

d = deque([1, 2, 3])
print("init", list(d), d.maxlen is None or d.maxlen == -1)
d.append(4)
d.appendleft(0)
print("append", list(d))
print("pop", d.pop(), d.popleft())
d.extend([5, 6])
d.extendleft([-1, -2])
print("extend", list(d))
d.rotate(2)
print("rotate", list(d))
print("count", d.count(2), d.index(2))
d.remove(2)
print("remove", list(d))
d.insert(1, 99)
print("insert", list(d))
d.reverse()
print("reverse", list(d))
c = d.copy()
print("copy", list(c), c is d)
d.clear()
print("clear", list(d))

# --- expect ---
# init [1, 2, 3] True
# append [0, 1, 2, 3, 4]
# pop 4 0
# extend [-2, -1, 1, 2, 3, 5, 6]
# rotate [5, 6, -2, -1, 1, 2, 3]
# count 1 5
# remove [5, 6, -2, -1, 1, 3]
# insert [5, 99, 6, -2, -1, 1, 3]
# reverse [3, 1, -1, -2, 6, 99, 5]
# copy [3, 1, -1, -2, 6, 99, 5] False
# clear []
