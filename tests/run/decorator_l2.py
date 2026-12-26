# Unknown decorators (L2) and runtime semantics of @lru_cache
from functools import lru_cache

def deco(f):
    def wrapper(a: int, b: int) -> int:
        return f(a, b) + 10
    return wrapper

@deco
def add(a: int, b: int) -> int:
    return a + b

print(add(2, 3))

def twice(f):
    def wrapper(a: int, b: int) -> int:
        return f(a, b) * 2
    return wrapper

@deco
@twice
def mul(a: int, b: int) -> int:
    return a * b

print(mul(2, 3))

# lru_cache really caches: the function body runs only 2 times (once for 4 and once for 5)
calls = 0

@lru_cache
def slow(n: int) -> int:
    global calls
    calls = calls + 1
    return n * 2

print(slow(4), slow(4), slow(5), calls)

# --- expect ---
# 15
# 22
# 8 8 10 2
