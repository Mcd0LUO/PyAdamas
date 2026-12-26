# Bare container annotation type hole: always-green regression anchor (current behavior unchanged; pins already-correct semantics).
#
# Background: in `def f(xs: list)`, bare `list` parses as `list[fresh_hole]`
# (bare container branch in src/typecheck/annotation.cpp), but typecheck_sig.cpp:184-186
# also counts "the whole annotation is a bare container name" as `Param::ann_unknown`
# (see contract.cpp:113-119 annotation_spells_any / :76-80 bare_container_name);
# so the early return `if (p.ann_unknown && !p.inferred) return;` in call.cpp:198
# triggers and fill_holes_recursive at call.cpp:259-265 is never reached;
# the hole stays unfilled and the signature stops at
# `func(list[unknown])`.
#
# Effect: `def g(xs)` (unannotated) infers `list[int]` from call-site arguments,
#       while `def g(xs: list)` (bare list) stays at `list[unknown]` -- annotating is worse than not annotating.
# When the body needs a static element type, unknown-element comparisons collide with
# the "None and 0 share one representation" rule in docs/reference/compatibility.md:75,
# treating 0 as None and raising TypeError. Minimal criterion (currently red, turns green after fix) is in section 9.
#
# Therefore this file only asserts semantics already correct and unchanged after the layer-1 fix:
#   1) unannotated params infer concrete element types and run correctly;
#   2) bare list annotations run correctly where element static type is not needed (len / index arithmetic);
#   3) bare list annotation + body appending a concrete-typed literal -- the only shape where
#      the hole converges via post-body backfill (src/typecheck/func.cpp:309-320), already reaching list[int];
#   4) holes in **nested** bare containers (dict[str, list]) are filled from call sites today -- proving
#      fill_holes_recursive itself works; the bug is ann_unknown early-return blocking
#      "whole annotation is a bare container";
#   5) sorting list[int] without 0 through a bare list param is correct today (the with-0 case is a known gap,
#      intentionally not asserted: pinning "currently raises" would turn red after the fix).
#
# Deliberately do NOT pass both list[int] and list[str] to the same bare list function (polymorphic call site):
# that path goes through polymorphic degradation in call.cpp:307-315, which will change during the layer-1 fix --
# an intermediate version was measured to degrade it from `func(list[unknown])` to `func(unknown)`,
# making codegen report `sorted() cannot iterate over 'unknown'`. That defect is pre-existing, not introduced here,
# recorded separately as task-6 (preserve structure on polymorphic degradation).
# Putting polymorphism into a regression anchor would tie an always-green file to a moving soundness bug.
#
# After the fix, append here (writing these now would fail until the layer-1 fix / cross-module support):
#   def fixed(xs: list) -> list:
#       return sorted(xs)
#   print(fixed([0, 1, 2]))     # currently TypeError; should be [0, 1, 2] after fix
#   def fixed2(xs: list) -> int:
#       return xs[0].bit_length()
#   print(fixed2([1, 2, 3]))    # currently TypeError; should be 1 after fix
#
# Compare: python3 tests/run/bare_list_annotation_hole.py (CPython 3.14) byte-for-byte.


def unannotated_arith(xs) -> int:
    return xs[0] + xs[-1]


def bare_arith(xs: list) -> int:
    return xs[0] + xs[-1]


def explicit_arith(xs: list[int]) -> int:
    return xs[0] + xs[-1]


data: list[int] = [1, 2, 3]
print(unannotated_arith(data), bare_arith(data), explicit_arith(data))


def unannotated_len(xs) -> int:
    return len(xs)


def bare_len(xs: list) -> int:
    return len(xs)


print(unannotated_len(data), bare_len(data))


# 3) Shape that converges via post-body backfill: the body appends a concrete-typed literal.
def bare_append(xs: list) -> int:
    xs.append(64)
    return xs[0] + xs[-1]


print(bare_append([1, 2, 3]))


# 4) Nested bare container holes are filled today: call site dict[str, list[int]] fills inner list hole with int.
def nested_container(d: dict[str, list]) -> int:
    total = 0
    for x in d['k']:
        total = total + x
    return total


nested: dict[str, list[int]] = {'k': [1, 2, 3]}
print(nested_container(nested))


# 5) Elements without 0 do not hit "0 and None share representation"; bare list param sorting is correct today.
#    Keep the two functions separate (each monomorphic) to avoid the moving polymorphic degradation path.
def bare_sorted_ints(xs: list) -> list:
    return sorted(xs)


def bare_sorted_strs(xs: list) -> list:
    return sorted(xs)


nonzero: list[int] = [5, 1, 8, 3, 8, 2]
print(bare_sorted_ints(nonzero))

strings: list[str] = ['pear', 'apple', 'fig']
print(bare_sorted_strs(strings))

# --- expect ---
# 4 4 4
# 3 3
# 65
# 6
# [1, 2, 3, 5, 8, 8]
# ['apple', 'fig', 'pear']
