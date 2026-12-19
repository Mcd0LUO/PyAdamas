"""bisect 模块的 pyadamas 子集（纯 pyadamas 源码）。

当前只覆盖有序 int 列表；支持 bisect_left / bisect_right / bisect /
insort_left / insort_right / insort，以及 key= 参数（CPython 3.10+：
key 只作用于列表元素，x 需由调用方先 key 化；insort 内部对 x 做 key）。
hi 省略（默认 -1）表示列表末尾；显式 hi=0 表示空区间，lo<0 抛 ValueError。

list[float] 扩展尝试结论（2026-11-23）：**做不到**。见 docs/archive/
stdlib-gaps.md 第 8 节：共享模块的函数签名要么是 list[int]（拒绝 float 实参），
要么是 list[unknown]/裸 list（fresh_hole 被首个调用点定型，混合 int/float 调用时
float 元素读出乱码）。只有改成编译期泛型（需动 src/）才能同时支持两者；
本次保持 list[int] 不动，不破坏已有 API。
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
