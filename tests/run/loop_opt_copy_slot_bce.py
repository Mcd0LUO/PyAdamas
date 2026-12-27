# pyadamas: loop-opt
# Integer loop affine BCE (PYADAMAS_LOOP_OPT) IV copy-slot predicate regression.
#
# The old predicate only required 'the copy slot's write block dominates the candidate block' and ignored instruction order within the block:
#   for i in range(10):
#       a[j] = i     # here j is still the old value from outside the loop
#       j = i
# store(j) and load(j) are in the same block but the write is later, so block-level dominance is always true -- the guard proves
# in-bounds per this round's IV, but the cloned loop does an unchecked write with the old j (out-of-bounds write / SIGSEGV / negative index writing
# before the heap). Now the copy slot's write must dominate the load that reads it: across blocks compare dominance,
# within a block the write must come first.
#
# Every function keeps a self-recursive edge: the copy in the main function is not versioned after inlining,
# so a real gating bug would not be caught.
def stale_index(a: list[int], n: int) -> int:
    if n < 0:
        return stale_index(a, n + 1)
    j: int = 1000
    s: int = 0
    for i in range(10):
        a[j] = i
        j = i
        s = s + i
    return s


def stale_while(a: list[int], n: int) -> int:
    if n < 0:
        return stale_while(a, n + 1)
    j: int = 999
    i: int = 0
    s: int = 0
    while i < 10:
        a[j] = i
        j = i
        s = s + i
        i = i + 1
    return s


def stale_negative(a: list[int], n: int) -> int:
    if n < 0:
        return stale_negative(a, n + 1)
    j: int = -1
    s: int = 0
    for i in range(6):
        a[j] = 100 + i
        j = i
        s = s + 1
    return s


def write_first(a: list[int], n: int) -> int:
    if n < 0:
        return write_first(a, n + 1)
    j: int = 7
    s: int = 0
    for i in range(8):
        j = i
        a[j] = a[j] + 3
        s = s + a[j]
    return s


def two_copies(a: list[int], n: int) -> int:
    if n < 0:
        return two_copies(a, n + 1)
    s: int = 0
    for i in range(8):
        k: int = i
        j: int = k
        a[j] = a[j] + 2
        s = s + a[j]
    return s


def stale_in_range(a: list[int], n: int) -> int:
    if n < 0:
        return stale_in_range(a, n + 1)
    j: int = 3
    s: int = 0
    for i in range(5):
        a[j] = j * 10 + i
        j = i
        s = s + 1
    return s


def run(name: str, fn: object, a: list[int]) -> None:
    # Evaluate first then print: PyAdamas' print expands at lowering time and arguments are computed while printing
    # (a documented difference in docs/reference/compatibility.md); keep both sides comparable.
    try:
        r: int = fn(a, 1)
        print(name, r)
    except IndexError:
        print(name, "IndexError")
    print(name, a)


a1: list[int] = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
run("stale", stale_index, a1)
a2: list[int] = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
run("while", stale_while, a2)
a3: list[int] = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
run("negative", stale_negative, a3)
a4: list[int] = [1, 2, 3, 4, 5, 6, 7, 8]
run("writefirst", write_first, a4)
a5: list[int] = [1, 2, 3, 4, 5, 6, 7, 8]
run("twocopies", two_copies, a5)
a6: list[int] = [0, 0, 0, 0, 0]
run("inrange", stale_in_range, a6)

# --- expect ---
# stale IndexError
# stale [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
# while IndexError
# while [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
# negative 6
# negative [101, 102, 103, 104, 105, 0, 0, 0, 0, 100]
# writefirst 60
# writefirst [4, 5, 6, 7, 8, 9, 10, 11]
# twocopies 52
# twocopies [3, 4, 5, 6, 7, 8, 9, 10]
# inrange 5
# inrange [1, 12, 23, 34, 0]
