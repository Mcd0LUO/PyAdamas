# User functions shadowing builtin names: module-level def abs/round/len/str/max/issubclass calls should hit
# the user function; a local parameter named like a builtin is called indirectly as a function value.
def abs(x: int) -> int:
    return x + 100


def round(x: int) -> int:
    return x + 1000


def len(x: int) -> int:
    return x * 2


def str(x: int) -> int:
    return x + 3


def max(a: int, b: int) -> int:
    return a - b


def issubclass(x: int) -> int:
    return x + 5


def sum(a: int, b: int) -> int:
    return a * b


def double(x: int) -> int:
    return x * 2


def apply_fn(abs, x: int) -> int:
    return abs(x)


print(abs(-5), round(5), len(7), str(4))
print(max(9, 4), issubclass(1), sum(3, 4))
f = abs
print(f(1))
print(apply_fn(double, 21))

# --- expect ---
# 95 1005 14 7
# 5 6 12
# 101
# 42
