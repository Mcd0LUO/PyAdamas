# module class __iter__ returning a generator (weakref.WeakSet) --
# for-loop generator continuation + list(class generator) materialization.
import weakref


class C:
    pass


a = C()
b = C()
ws = weakref.WeakSet([a, b])
n = 0
for x in ws:
    n += 1
print(n, len(list(ws)))

