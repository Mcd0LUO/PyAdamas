# Transparent huge page hint for large list data buffers (PYADAMAS_HUGEPAGE, runtime/rt_list.c) regression.
#
# Covers:
#   * append filling of a >=2 MiB list (262144 elements x 8 B): takes the list_buf_grow large malloc path,
#     madvise(MADV_HUGEPAGE) hints the kernel before the first touch; strided writes + sequential
#     sweep with the same shape as the sieve of Eratosthenes;
#   * both sides of the 2 MiB boundary (2 MiB-1 elements vs 2 MiB+ elements) have the same semantics;
#   * large-list realloc growth (append after filling) and indexed/sliced reads;
#   * madvise is only a hint: any kernel/platform/switch (PYADAMAS_HUGEPAGE=0) silently skips it,
#     output must be byte-identical.


def fill(n: int, v: int) -> list:
    xs: list[int] = []
    i = 0
    while i < n:
        xs.append(v)
        i = i + 1
    return xs


def mark(xs: list, p: int) -> int:
    n = len(xs)
    q = p * p
    while q < n:
        xs[q] = 0
        q = q + p
    return n


def count_one(xs: list) -> int:
    n = len(xs)
    c = 0
    i = 0
    while i < n:
        if xs[i] == 1:
            c = c + 1
        i = i + 1
    return c


def sieve(n: int) -> int:
    flags: list[int] = fill(n, 1)
    flags[0] = 0
    flags[1] = 0
    p = 2
    while p * p < n:
        if flags[p] == 1:
            mark(flags, p)
        p = p + 1
    return count_one(flags)


BIG = 270000
EDGE = 262144

a = fill(BIG, 1)
print('big', len(a), a[0], a[BIG - 1], count_one(a))
s = sieve(BIG)
print('sieve', s)
e = fill(EDGE, 1)
e[EDGE - 1] = 7
print('edge', len(e), e[0], e[EDGE - 1], count_one(e))
small = fill(EDGE - 1, 1)
print('below', len(small), count_one(small))
grown = fill(8, 2)
i = 0
while i < BIG:
    grown.append(2)
    i = i + 1
print('grow', len(grown), grown[0], grown[BIG + 7], grown[BIG - 1])
sl = grown[0:5]
print('slice', len(sl), sl[0], sl[4])

# --- expect ---
# big 270000 1 1 270000
# sieve 23642
# edge 262144 1 7 262143
# below 262143 262143
# grow 270008 2 2 2
# slice 5 2 2
