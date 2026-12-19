# 容器内的可调用实例必须走 __call__，不能当构造器（0.953 前是静默错值）。


class C:
    def __call__(self):
        return 42


r = C()
print(r())
a = [C()]
print(a[0]())
d = {}
d[1] = C()
print(d[1]())
t = (C(),)
print(t[0]())

# --- expect ---
# 42
# 42
# 42
# 42
