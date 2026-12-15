def f(**kw: int) -> None:
    print(kw)

x = {"a": 1}
y = {"b": 2}
f(**x, **y)
f(z=3, **x)
f(**x, z=3)

def mark(i: int) -> int:
    print(i)
    return i

try:
    f(**x, a=mark(1), b=mark(2))
except TypeError:
    print("dup")

def later() -> int:
    print("unexpected")
    return 2

try:
    f(a=1, **x, b=later())
except TypeError:
    print("stopped")

try:
    f(**x, **x)
except TypeError:
    print("dup")


def by_position(a: int, /, **kw: int) -> None:
    print(a, kw)

d = {"a": 2}
by_position(3, **d)

# --- expect ---
# {'a': 1, 'b': 2}
# {'z': 3, 'a': 1}
# {'a': 1, 'z': 3}
# 1
# 2
# dup
# stopped
# dup
# 3 {'a': 2}
