# big with builtins/containers: sum, min/max, container elements, % formatting
# Each segment is wrapped in a separate function to avoid same-name variable/class conflicts across segments.

def _case_1() -> None:
    # 439: sum() supports big elements and big starting values (exact accumulation, no wrap).
    # Lowering used to emit a bare Bin Add in the accumulation loop while big addition is a runtime function -- so
    # even with type checking relaxed it added big pointers as integers (measured segfault).

    xs: list[big] = [1180591620717411303424, 1, 2]
    print(sum(xs))
    print(sum(xs, 10))

    empty: list[big] = []
    print(sum(empty))

    big_start: big = 2361183241434822606848
    print(sum(xs, big_start))

    # Ordinary int and float paths are unaffected
    ints: list[int] = [1, 2, 3]
    print(sum(ints))
    floats: list[float] = [1.5, 2.5]
    print(sum(floats))

def _case_2() -> None:
    # 440: min()/max() support big (comparison through runtime pa_big_cmp).
    # Bare Cmp codegen has no big path and compares big pointers as integers -- so aggregation comparisons
    # go through take_new(): big uses BigCmp first, then compares with 0.

    xs: list[big] = [1180591620717411303424, 5, 1180591620717411303425]
    print(max(xs))
    print(min(xs))

    print(max(1180591620717411303424, 5))
    print(min(5, 1180591620717411303424))
    print(max(1, 2, 3))
    print(min(3, 2, 1))

    neg: list[big] = [-1180591620717411303424, -5]
    print(max(neg))
    print(min(neg))

    # Ordinary paths unaffected
    ints: list[int] = [3, 1, 2]
    print(max(ints), min(ints))
    floats: list[float] = [1.5, 2.5]
    print(max(floats), min(floats))
    strs: list[str] = ["b", "a"]
    print(max(strs), min(strs))

def _case_3() -> None:
    # 441: full big container chain -- in / index / count / remove / sort / sorted / equality
    # plus big keys in dict/set.
    #
    # Key point: these comparisons happen in **runtime container code**; the compiler only passes a 'how to compare'
    # kind: lookup uses key_kind (4 = big, by value), sorting uses descriptor char 'b',
    # dict/set keys use hash kind 9 (raw-or-big, value hash + pa_big_eq).

    xs: list[big] = [1180591620717411303425, 5, 1180591620717411303424]
    print(1180591620717411303424 in xs)
    print(6 in xs)
    print(xs.index(5))
    print(xs.count(5))
    print(xs.count(1180591620717411303424))

    ys: list[big] = [1180591620717411303425, 5, 1180591620717411303424]
    ys.remove(5)
    print(ys)

    print(sorted(xs))
    zs: list[big] = [3, 1, 2]
    zs.sort()
    print(zs)

    print([7] == [7])
    a: list[big] = [1180591620717411303424]
    b: list[big] = [1180591620717411303424]
    print(a == b)
    print(a == [5])

    d: dict[big, str] = {}
    d[1180591620717411303424] = "big"
    k: big = 1180591620717411303424
    print(d[k])
    print(len(d))
    print(k in d)
    print(5 in d)

    s: set[big] = {1180591620717411303424, 5}
    print(len(s))
    print(1180591620717411303424 in s)
    print(6 in s)

def _case_4() -> None:
    # 446: `%` formatting supports big (d/i/u/x/X/o and s/r).
    # The descriptor had no big slot and fell to `x` -> "unsupported format argument type".
    # Now uses the B slot: integer conversion goes through pa_big_fmt (shared with format()),
    # s/r use decimal strings.

    b: big = 1180591620717411303424
    n: big = -1180591620717411303424
    s: big = 5
    print("%d" % b)
    print("%x" % b)
    print("%o" % b)
    print("%10d|" % s)
    print("%-10d|" % s)
    print("%+d" % s)
    print("%05d" % s)
    print("%d" % n)
    print("%5d|" % n)
    print("%+d" % n)
    print("%d%%" % b)
    print("%s" % b)
    print("%r" % b)

_case_1()
_case_2()
_case_3()
_case_4()

# --- expect ---
# 1180591620717411303427
# 1180591620717411303437
# 0
# 3541774862152233910275
# 6
# 4.0
# 1180591620717411303425
# 5
# 1180591620717411303424
# 5
# 3
# 1
# -5
# -1180591620717411303424
# 3 1
# 2.5 1.5
# b a
# True
# False
# 1
# 1
# 1
# [1180591620717411303425, 1180591620717411303424]
# [5, 1180591620717411303424, 1180591620717411303425]
# [1, 2, 3]
# True
# True
# False
# big
# 1
# True
# False
# 2
# True
# False
# 1180591620717411303424
# 400000000000000000
# 200000000000000000000000
#          5|
# 5         |
# +5
# 00005
# -1180591620717411303424
# -1180591620717411303424|
# -1180591620717411303424
# 1180591620717411303424%
# 1180591620717411303424
# 1180591620717411303424
