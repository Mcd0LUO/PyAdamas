# while-form slice-copy idiom (while i < N: dst.append(src[i]); i += 1
# -> pa_list_copy_range) semantics pinning.
#
# Shares the same runtime entry as the for k in range(lo,hi): dst.append(src[k]) form;
# here only the while-form specifics are pinned:
#   1. Normal copies of int/str/float/tuple across the inline capacity (8/9/20) and float kind4;
#   2. Final loop variable: normal end i == N; i0 >= N zero iterations keeps i0; i0 < 0 normalizes negative
#      indices per element (the batch slow path and per-element loop follow the same contract);
#   3. Out of range hi > len(src): the slow path raises IndexError at the same index (type/message
#      matching CPython); when source and target alias (dst is src), append-then-read iterates by i<N not len;
#   4. Appending into a non-empty dst, str element refcounting (batch retain), both increment statement forms;
#   5. The increment-then-append form **must not** be recognized (the order matters when the value references i): the per-element
#      fallback must match CPython;
#   6. Loops inside try are not recognized (intermediate i progress is observable on exception, fail closed).

DATA = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]


def copy_basic(n: int) -> list[int]:
    out: list[int] = []
    i = 0
    while i < n:
        out.append(DATA[i])
        i += 1
    print("i=", i)
    return out


r = copy_basic(8)
print("basic8", len(r), r[7])
r = copy_basic(10)
print("basic10", len(r), r[0], r[9])
r = copy_basic(0)
print("basic0", len(r))
r = copy_basic(-3)
print("basicneg", len(r))

# Non-zero / negative start: when the loop variable's initial value is not 0 the batch lo is that value
def copy_from(start: int, stop: int) -> list[int]:
    out: list[int] = []
    i = start
    while i < stop:
        out.append(DATA[i])
        i += 1
    print("from_i=", i)
    return out


r = copy_from(3, 7)
print("from3_7", len(r), r[0], r[3])
r = copy_from(-2, 2)
print("fromneg", len(r), r[0], r[3])
r = copy_from(8, 8)
print("fromempty", len(r))

# Append into a non-empty dst
def append_to(dst: list[int], n: int) -> list[int]:
    i = 0
    while i < n:
        dst.append(DATA[i])
        i += 1
    print("append_i=", i)
    return dst


pre: list[int] = [1, 2, 3]
r = append_to(pre, 4)
print("nonempty", r)

# Element types: str (heap kind1, batch retain) / float (kind4) / tuple
STRS = ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"]


def copy_str(n: int) -> list[str]:
    out: list[str] = []
    i = 0
    while i < n:
        out.append(STRS[i])
        i += 1
    return out


s = copy_str(9)
print("str", len(s), s[0], s[8])
FLOATS = [1.5, 2.5, 3.5, 4.5]


def copy_float(n: int) -> list[float]:
    out: list[float] = []
    i = 0
    while i < n:
        out.append(FLOATS[i])
        i += 1
    return out


print("float", copy_float(4))
TUPS = [(1, 2), (3, 4), (5, 6)]


def copy_tup(n: int) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    i = 0
    while i < n:
        out.append(TUPS[i])
        i += 1
    return out


t = copy_tup(3)
print("tuple", len(t), t[0], t[2])

# Out of range: the batch slow path and per-element loop raise IndexError at the same position
def copy_oob(src: list[int], hi: int) -> list[int]:
    out: list[int] = []
    i = 0
    while i < hi:
        out.append(src[i])
        i += 1
    return out


try:
    copy_oob([7, 8, 9], 5)
except IndexError:
    print("oob IndexError")

# Source/target alias: iterate by i < N (not len(src)), append-then-read
def copy_alias(n: int) -> list[int]:
    xs: list[int] = [1, 2, 3]
    i = 0
    while i < n:
        xs.append(xs[i])
        i += 1
    print("alias_i=", i)
    return xs


xs2 = copy_alias(5)
print("alias", xs2)

# Increment forms: i = i + 1 / i = 1 + i / i += 1 are all recognized
def copy_inc_forms(n: int) -> list[int]:
    a: list[int] = []
    i = 0
    while i < n:
        a.append(DATA[i])
        i = i + 1
    b: list[int] = []
    j = 0
    while j < n:
        b.append(DATA[j])
        j += 1
    c: list[int] = []
    k = 0
    while k < n:
        c.append(DATA[k])
        k = 1 + k
    return a + b + c


print("incforms", len(copy_inc_forms(4)))

# Increment before append: the value references i and order decides semantics; must not be swallowed by the idiom
def incr_first(src: list[int], hi: int) -> list[int]:
    out: list[int] = []
    i = 0
    while i < hi:
        i += 1
        out.append(src[i])
    return out


print("incrfirst", incr_first([10, 11, 12, 13, 14], 3))

# Loops in try fail closed (the batch version's intermediate i progress differs on exception)
def in_try(src: list[int], hi: int) -> list[int]:
    out: list[int] = []
    i = 0
    try:
        while i < hi:
            out.append(src[i])
            i += 1
    except IndexError:
        print("in_try caught i=", i)
    return out


out = in_try([1, 2], 4)
print("in_try out=", out)

# --- expect ---
# i= 8
# basic8 8 80
# i= 10
# basic10 10 10 100
# i= 0
# basic0 0
# i= 0
# basicneg 0
# from_i= 7
# from3_7 4 40 70
# from_i= 2
# fromneg 4 90 20
# from_i= 8
# fromempty 0
# append_i= 4
# nonempty [1, 2, 3, 10, 20, 30, 40]
# str 9 a i
# float [1.5, 2.5, 3.5, 4.5]
# tuple 3 (1, 2) (5, 6)
# oob IndexError
# alias_i= 5
# alias [1, 2, 3, 1, 2, 3, 1, 2]
# incforms 12
# incrfirst [11, 12, 13]
# in_try caught i= 2
# in_try out= [1, 2]
