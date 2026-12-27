# Dynamic calls passing float arguments: float values must travel in xmm, not in integer argument registers.
#
# Before the fix functools.reduce picked the implementation from the result domain only: when the result domain was unknown (bare list
# parameter, unannotated return) it used the integer version, and float element bit patterns went into %rdi as integers,
# silently wrong (reduce(fadd, [1.5, 2.5]) printed 4612811918334230528 instead of 4.0).
# Now the implementation is picked from the callback parameter domain: two float parameters use the double version.
import functools


def fadd(a: float, b: float) -> float:
    return a + b


def show(a: float, b: float) -> None:
    print("show", a + b)


# Bare list parameter: element domain unknown, only the callback signature determines the argument domain.
def fold(xs: list) -> float:
    return functools.reduce(fadd, xs)


print("fold", fold([1.5, 2.5]))
print("fold3", fold([1.5, 2.5, 3.5]))
print("fold1", fold([2.5]))


# The unknown result domain must also work (this line printed 4616189618054758400 before the fix).
def fold_unknown(xs: list):
    return functools.reduce(fadd, xs)


print("fold_unknown", fold_unknown([1.5, 2.5]))


# list[int] + float callback: elements promote to double one by one, then fold.
def fold_int(xs: list[int]) -> float:
    return functools.reduce(fadd, xs)


print("fold_int", fold_int([1, 2]))


# list[float] parameter (already correct before the fix; kept as a non-regression pin).
def fold_float(xs: list[float]) -> float:
    return functools.reduce(fadd, xs)


print("fold_float", fold_float([1.5, 2.5]))


# With an initial value.
def fold_init(xs: list) -> float:
    return functools.reduce(fadd, xs, 10.0)


print("fold_init", fold_init([1.5, 2.5]))


# Unannotated parameter type (fully unknown entry).
def fold_untyped(xs) -> float:
    return functools.reduce(fadd, xs)


print("fold_untyped", fold_untyped([1.5, 2.5]))


# Direct unknown function-value call: the function value comes from a bare list, static signature invisible.
# The call-site argument is a float variable, passed in xmm; the callee prints its own result.
fs: list = [show]
k = fs[0]
k(1.5, 2.5)
k(2.5, 2.5)

# The same function called with both domains: an int list still folds with integer semantics.
def addi(a: int, b: int) -> int:
    return a + b


def fold_ints(xs: list) -> int:
    return functools.reduce(addi, xs)


print("fold_ints", fold_ints([1, 2, 3]))

# String callbacks are unaffected.
def sadd(a: str, b: str) -> str:
    return a + b


def fold_strs(xs: list) -> str:
    return functools.reduce(sadd, xs)


print("fold_strs", fold_strs(["a", "b", "c"]))
# --- expect ---
# fold 4.0
# fold3 7.5
# fold1 2.5
# fold_unknown 4.0
# fold_int 3.0
# fold_float 4.0
# fold_init 14.0
# fold_untyped 4.0
# show 4.0
# show 5.0
# fold_ints 6
# fold_strs abc
