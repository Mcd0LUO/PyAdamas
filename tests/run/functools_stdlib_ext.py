# functools stdlib extension: native module + stdlib/functools.py additions.
# These names are not in native functools -- under the old hardcoded builtin list, a same-named stdlib source
# was blocked by the builtin list and never loaded.
import functools
from functools import cache, update_wrapper, WRAPPER_ASSIGNMENTS, WRAPPER_UPDATES


@cache
def fib(n: int) -> int:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)


print(fib(10))


def inc(n: int) -> int:
    return n + 1


g = update_wrapper(inc, inc)
print(g(41))

print(len(WRAPPER_ASSIGNMENTS) > 0)
print(WRAPPER_UPDATES[0])

# Module-attribute extension globals: both value read and call must work.
print(functools.update_wrapper(inc, inc)(1))
print(len(functools.WRAPPER_ASSIGNMENTS))

# Native names unaffected (native takes priority, still uses compiler builtin lowering).
print(functools.reduce(lambda a, b: a + b, [1, 2, 3, 4]))
# --- expect ---
# 55
# 42
# True
# __dict__
# 2
# 6
# 10
