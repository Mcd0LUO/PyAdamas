# weakref 最小切片（0.953）：class ref + __call__，底层走运行期旁表。
import weakref


class C:
    pass


o = C()
r = weakref.ref(o)
print(r() is not None)
del o
print(r() is None)

a = C()
b = C()
r1 = weakref.ref(a)
r2 = weakref.ref(b)
del a
print(r1() is None, r2() is not None)

# --- expect ---
# True
# True
# True True
