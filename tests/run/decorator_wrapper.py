# `@decorator` + variadic wrapper.
#
# It used to be a **segfault**: desugaring moved an 'unknown simple-name decorator' into a temporary
# `__pyadamas$dec_N = deco` and `add = __pyadamas$dec_N(add)`, and calling through a temporary loses the Func type,
# so `add` kept its original signature -- the call site assembled 2 fixed arguments, the wrapper's `*args` dereferenced
# the first argument as a list pointer, and `len(args)` read 0x1 and crashed.
#
# Two fixes:
# 1. desugar calls simple-name decorators **directly by name** (`add = deco(add)`), no temporary;
# 2. TypeChecker::assign swaps signatures when a function name rebinds to another function (Python allows it;
#    two Func types are not assignable to each other by default).
from functools import wraps


def deco(f):
    @wraps(f)
    def wrap(*args):
        return f(*args) + 1
    return wrap


@deco
def add(a: int, b: int) -> int:
    return a + b


print(add(1, 2))
print(add(10, 20))


def counter(f):
    @wraps(f)
    def wrap2(*args):
        print('calling', len(args))
        return f(*args)
    return wrap2


@counter
def triple(a: int, b: int, c: int) -> int:
    return a * 100 + b * 10 + c


print(triple(1, 2, 3))

# Multiple decorators


def plus1(f):
    def w(*a):
        return f(*a) + 1
    return w


def times2(f):
    def w(*a):
        return f(*a) * 2
    return w


@plus1
@times2
def base(x: int) -> int:
    return x


print(base(5))

# --- expect ---
# 4
# 31
# calling 3
# 123
# 11
