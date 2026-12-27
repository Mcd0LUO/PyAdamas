# weakref.WeakValueDictionary minimal slice : entries disappear automatically when values are released.
import weakref


class C:
    pass


a = C()
d = weakref.WeakValueDictionary()
d[1] = a
print(len(d), d[1] is a, 1 in d)
print(sorted(d.keys()))
del a
print(len(d), 1 in d, d.get(1) is None)
print(d.get(9) is None)
b = C()
d[2] = b
print(len(d), d.pop(2) is b, len(d))

# --- expect ---
# 1 True True
# [1]
# 0 False True
# True
# 1 True 0
