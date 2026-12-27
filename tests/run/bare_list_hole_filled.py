# Bare container annotations (def f(xs: list)) parameter hole: call-site arguments should fill it with a concrete element type.
#
# Background (old docs, removed, section 9): since 0.871 `annotation_spells_any()` counts
# 'the whole annotation is just a bare container name' into `Param::ann_unknown` (the contract layer exempts bare containers),
# so call.cpp's `if (p.ann_unknown && !p.inferred) return;` returned early and never reached
# fill_holes_recursive -- the hole was never filled and the signature stayed func(list[unknown]).
# Result: 'annotating a bare list was worse than no annotation': without it, call sites infer list[int].
#
# Once same_degradable_shell preserved structure under polymorphic degradation, hole filling can safely take over:
# single type converges, multiple types degrade to list[unknown] (keeping the container shell).
#
# Comparison: python3 tests/run/bare_list_hole_filled.py matches byte-for-byte.


def total(xs: list) -> int:
    s = 0
    for x in xs:
        s = s + x
    return s


data: list[int] = [1, 2, 3, 4]
print(total(data))


# Elements containing 0 must also work: in the unknown domain 0 and None share a representation (docs/reference/compatibility.md:75),
# and with an unfilled hole sorted treats 0 as None and raises TypeError.
def ordered(xs: list) -> list:
    return sorted(xs)


zeros: list[int] = [0, 3, 1, 2]
print(ordered(zeros))


# Multi-type call sites: after filling, heterogeneous arguments must keep the container shell (list[unknown]),
# not degrade to bare unknown (lowering would not recognize it as a container).
def first_len(xs: list) -> int:
    return len(xs)


nums: list[int] = [1, 2]
words: list[str] = ['a', 'b', 'c']
print(first_len(nums), first_len(words))

# --- expect ---
# 10
# [0, 1, 2, 3]
# 2 3
