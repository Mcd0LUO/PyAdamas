def f(a: int, b: int, c: int = 30) -> None:
    print(a, b, c)

x = [1]
y = [2]
def mark(n: int) -> int:
    print(n)
    return n

try:
    f(mark(1), mark(2), mark(3), mark(4))
except TypeError:
    print("many")

try:
    f(1)
except TypeError:
    print("missing")

try:
    f(1, 2, a=3)
except TypeError:
    print("dup")

try:
    f(**{"a": 2})
except TypeError:
    print("missing")

try:
    f(*x, **{"a": 2, "b": 3})
except TypeError:
    print("dup")

def fail() -> int:
    raise ValueError("stop")

try:
    f(*x, fail())
except ValueError:
    print("stopped")

# --- expect ---
# 1
# 2
# 3
# 4
# many
# missing
# dup
# missing
# dup
# stopped
