# Callable instances stored in containers must dispatch through __call__, not act as constructors (previously a silent wrong value).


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
