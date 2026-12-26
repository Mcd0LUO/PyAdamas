"""Sorted-list search and insertion (bisect) for pyadamas; int lists only.

Provides bisect_left, bisect_right, bisect, insort_left, insort_right and
insort. key= applies to list elements only, so callers must key the probe value
themselves (insort keys it internally). Omitted hi (default -1) means end of
list, explicit hi=0 means an empty range, and lo < 0 raises ValueError. Floats
are rejected because the shared signatures are list[int]; supporting both would
need compile-time generics.
"""


def bisect_left(a: list[int], x: int, lo: int = 0, hi: int = -1,
                key: object = None) -> int:
    if lo < 0:
        raise ValueError("lo must be non-negative")
    if hi < 0:
        if hi == -1:
            hi = len(a)
        else:
            hi = 0
    elif hi > len(a):
        hi = len(a)
    while lo < hi:
        mid = (lo + hi) // 2
        v = a[mid]
        if not (key is None):
            v = key(v)
        if v < x:
            lo = mid + 1
        else:
            hi = mid
    return lo


def bisect_right(a: list[int], x: int, lo: int = 0, hi: int = -1,
                 key: object = None) -> int:
    if lo < 0:
        raise ValueError("lo must be non-negative")
    if hi < 0:
        if hi == -1:
            hi = len(a)
        else:
            hi = 0
    elif hi > len(a):
        hi = len(a)
    while lo < hi:
        mid = (lo + hi) // 2
        v = a[mid]
        if not (key is None):
            v = key(v)
        if x < v:
            hi = mid
        else:
            lo = mid + 1
    return lo


def bisect(a: list[int], x: int, lo: int = 0, hi: int = -1,
           key: object = None) -> int:
    return bisect_right(a, x, lo, hi, key)


def insort_left(a: list[int], x: int, lo: int = 0, hi: int = -1,
                key: object = None) -> None:
    kx = x
    if not (key is None):
        kx = key(x)
    a.insert(bisect_left(a, kx, lo, hi, key), x)


def insort_right(a: list[int], x: int, lo: int = 0, hi: int = -1,
                 key: object = None) -> None:
    kx = x
    if not (key is None):
        kx = key(x)
    a.insert(bisect_right(a, kx, lo, hi, key), x)


def insort(a: list[int], x: int, lo: int = 0, hi: int = -1,
           key: object = None) -> None:
    insort_right(a, x, lo, hi, key)
