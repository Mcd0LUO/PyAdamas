# weakref.WeakValueDictionary 最小切片（0.953）：值释放后条目自动消失。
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
