# pyadamas: loop-opt
# Checked-index versioning of dual-IV cancel loops (PYADAMAS_DUAL_IV_BCE, on by default) semantics.
#
# Shape: `while i < m: t = a[i]; a[i] = a[m]; a[m] = t; i += 1; m -= 1`
#       (i starts at 0 and +1 per iter, m starts at m0 and -1 per iter, enter body when i<m).
# Version guard: m0 < len(a) (+ store base elem_kind==0). Must cover:
#   1. Guard passes (unchecked clone loop): normal length, m0 == len-1 boundary,
#      multiple iterations, same function called multiple times;
#   2. Guard fails (fall back to checked loop): when m0 >= len, IndexError type/timing/
#      partial state match CPython; kind!=0 (list[float] kind4) also falls back;
#   3. Zero iterations: m0 == 0 / m0 < 0;
#   4. Non-canonical shapes (i starts non-zero, heap element type str) not recognized, semantics unchanged.
#
# Each function is wrapped in `while r < 1:`: ensures the inner swap loop header is reachable
# again via an outer back edge (rotate pass declines "no outside predecessor"), so the 2-block loop
# shape is stable; otherwise a general while is rotated into 3 blocks and this pass does not enter.


def flip(a: list[int]) -> list[int]:
    guard = 0
    while guard == 0:
        m = a[0]
        i = 0
        while i < m:
            t = a[i]
            a[i] = a[m]
            a[m] = t
            i += 1
            m -= 1
        guard = 1
    return a


def flip_order(a: list[int]) -> list[int]:
    # Two IV stores in reverse order (m -= 1 before i += 1): candidate access still before stores.
    guard = 0
    while guard == 0:
        m = a[0]
        i = 0
        while i < m:
            t = a[i]
            a[i] = a[m]
            a[m] = t
            m -= 1
            i += 1
        guard = 1
    return a


def flipf(a: list[float]) -> list[float]:
    # float element (list[float] elem_kind==4) -> kind guard fails, falls back to checked loop.
    guard = 0
    while guard == 0:
        m = 3
        i = 0
        while i < m:
            t = a[i]
            a[i] = a[m]
            a[m] = t
            i += 1
            m -= 1
        guard = 1
    return a


def flip_nonzero_start(a: list[int]) -> list[int]:
    # i starts at 1 != 0 -> pass does not recognize (shape mismatch), uses original loop.
    guard = 0
    while guard == 0:
        m = a[0]
        i = 1
        while i < m:
            t = a[i]
            a[i] = a[m]
            a[m] = t
            i += 1
            m -= 1
        guard = 1
    return a


def flip_str(a: list[str]) -> list[str]:
    # Heap element (str) -> unchecked read payload semantics unproven, pass does not recognize.
    guard = 0
    while guard == 0:
        m = 2
        i = 0
        while i < m:
            t = a[i]
            a[i] = a[m]
            a[m] = t
            i += 1
            m -= 1
        guard = 1
    return a


# 1) Guard passes: normal iterations (outer runs twice, 2nd round m0 uses flipped a[0])
print(flip([1, 2, 3, 4, 5]))
print(flip([4, 8, 6, 2, 7, 1, 3, 5]))
print(flip([2, 9, 4]))
# 2) Same function called multiple times (fresh list each time)
print(flip([1, 2]), flip([3, 4, 5, 6]), flip([5, 1, 2, 3, 4, 6]))
# 3) m0 == len-1 boundary (max valid index)
print(flip([4, 0, 1, 2, 3]))
# 4) Zero iterations: m0 == 0 / negative
print(flip([0, 7, 8]))
print(flip([-3, 7, 8]))
print(flip([-1]))
# 5) Reverse store order
print(flip_order([3, 1, 2, 4, 5]))
# 6) Guard fails: m0 >= len -> first round a[m0] out of bounds, IndexError; partial state unchanged
b = [7, 1, 2]
try:
    flip(b)
except IndexError:
    print('idxerr', b)
b = [4, 9, 8, 7]
try:
    flip(b)
except IndexError:
    print('idxerr4', b)
# 7) m0 == len is also out of bounds (guard must block)
b = [3, 1, 2]
try:
    flip(b)
except IndexError:
    print('idxerr_eq', b)
# 8) Empty list: m = a[0] raises IndexError before the loop
b = []
try:
    flip(b)
except IndexError:
    print('idxerr_empty', b)
# 9) float elements (kind4): kind guard fails -> fallback, result still correct
print(flipf([0.5, 1.5, 2.5, 3.5]))
print(flipf([3.5, 0.5, 2.5, 1.5]))
# 10) Non-canonical shapes: i starts non-zero / str elements, semantics match CPython
print(flip_nonzero_start([3, 1, 2, 4]))
print(flip_str(['a', 'b', 'c']))

# --- expect ---
# [2, 1, 3, 4, 5]
# [7, 2, 6, 8, 4, 1, 3, 5]
# [4, 9, 2]
# [2, 1] [6, 5, 4, 3] [6, 4, 3, 2, 1, 5]
# [3, 2, 1, 0, 4]
# [0, 7, 8]
# [-3, 7, 8]
# [-1]
# [4, 2, 1, 3, 5]
# idxerr [7, 1, 2]
# idxerr4 [4, 9, 8, 7]
# idxerr_eq [3, 1, 2]
# idxerr_empty []
# [3.5, 2.5, 1.5, 0.5]
# [1.5, 2.5, 0.5, 3.5]
# [3, 4, 2, 1]
# ['c', 'b', 'a']
