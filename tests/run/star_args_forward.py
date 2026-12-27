# `f(*args)` unpacking: fills the `*args` list item by item into the callee's fixed positional parameters .
#
# It used to report `'*' cannot be expanded before the fixed positional parameters are filled;
# pass the iterable after them or make the parameter count static` -- making the most common generic-wrapper
# 'forward arguments' idiom completely unusable.
#
# Implementation follows `elem_at` in aggregate.cpp: **read using the list's element domain first, then coerce to
# the parameter domain**. Reading directly in the parameter domain is wrong -- `*args`'s element domain is unknown, and
# treating heap pointers as scalars read them as integers (the first version segfaulted there; ASan pointed at the wrap's first statement).
def add(a: int, b: int) -> int:
    return a + b


def call2(f, *args):
    return f(*args)


print(call2(add, 1, 2))
print(call2(add, 10, 20))


def triple(a: int, b: int, c: int) -> int:
    return a * 100 + b * 10 + c


def call3(f, *args):
    return f(*args)


print(call3(triple, 1, 2, 3))

# Explicit arguments mixed with *args (remaining parameters filled from the list)


def call_mixed(f, x: int, *rest):
    return f(x, *rest)


print(call_mixed(add, 5, 7))

# --- expect ---
# 3
# 30
# 123
# 12
