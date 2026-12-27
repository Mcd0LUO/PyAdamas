# pyadamas: list-suffix
# In-place shrinking must not change other holders, loop variables, or treat item indexing as slicing.
def boxed(lo: int) -> int:
    src = [10, 20, 30]
    keep: list[list[int]] = []
    keep.append(src)
    n = len(src)
    if lo >= 0:
        rest: list[int] = []
        for k in range(lo, n):
            rest.append(src[k])
        src = rest
    return 100 * len(keep[0]) + len(src)

def dst_alias(lo: int) -> int:
    src = [10, 20, 30]
    alias: list[int] = []
    n = len(src)
    if lo >= 0:
        rest: list[int] = []
        alias = rest
        for k in range(lo, n):
            rest.append(src[k])
        src = rest
    return 100 * len(alias) + len(src)

def last_k(lo: int) -> int:
    src = [10, 20, 30]
    k = 88
    n = len(src)
    if lo >= 0:
        rest: list[int] = []
        for k in range(lo, n):
            rest.append(src[k])
        src = rest
    return k

def copy(lo: int, hi: int) -> int:
    src = [10, 20, 30]
    if hi > 0:
        rest: list[int] = []
        for k in range(lo, hi):
            rest.append(src[k])
        src = rest
    return len(src) * 100 + sum(src)

# The length taken before the last shrink cannot prove the next round is in bounds.
def stale() -> int:
    src = [10, 20, 30]
    n = len(src)
    for r in range(2):
        rest: list[int] = []
        for k in range(1, n):
            rest.append(src[k])
        src = rest
    return len(src)

def explicit_step(hi: int) -> int:
    src = [10, 20, 30]
    rest: list[int] = []
    for k in range(1, hi, 1):
        rest.append(src[k])
    return len(rest)

print(boxed(1), dst_alias(1))
print(last_k(1), last_k(3), last_k(4))
print(copy(1, 3), copy(-1, 1), copy(-3, 3), copy(6, 5))
try:
    print(copy(1, 4))
except IndexError:
    print("high")
try:
    print(copy(-4, 1))
except IndexError:
    print("low")
try:
    print(stale())
except IndexError:
    print("stale")
print(explicit_step(3))
# --- expect ---
# 302 202
# 2 88 88
# 250 240 720 0
# high
# low
# stale
# 2
