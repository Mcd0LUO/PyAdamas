# Minimal weakref.WeakSet slice: pure Python implementation, elements disappear automatically when freed.
import weakref


class C:
    pass


a = C()
b = C()
ws = weakref.WeakSet([a, b])
print(len(ws), a in ws, b in ws)
del a
print(len(ws), b in ws)
print(len(list(ws)))
n = 0
for x in ws:
    n += 1
print(n)
ws.discard(b)
print(len(ws))
ws.clear()
print(len(ws))

# --- expect ---
# 2 True True
# 1 True
# 1
# 1
# 0
# 0
