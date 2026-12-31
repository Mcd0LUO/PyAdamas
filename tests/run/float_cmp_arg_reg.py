# O2 pinned integer parameters in argument registers must survive float comparisons
# and float truthiness (scratch flag registers must not clobber live arg registers).


def cmp_eq(a: int, b: int, c: int, d: int, f0: float, f1: float) -> bool:
    return (f0 == f1) and d == 9


def cmp_lt(a: int, b: int, c: int, d: int, f0: float, f1: float) -> bool:
    return (f0 < f1) and d == 9


def cmp_ne(a: int, b: int, c: int, d: int, f0: float, f1: float) -> bool:
    return (f0 != f1) and d == 9


def float_not(a: int, b: int, c: int, d: int, x: float) -> bool:
    return (not x) and d == 9


def float_bool(a: int, b: int, c: int, d: int, x: float) -> bool:
    return bool(x) and d == 9


print(cmp_eq(1, 2, 3, 9, 2.5, 2.5))
print(cmp_lt(1, 2, 3, 9, 1.5, 2.5))
print(cmp_ne(1, 2, 3, 9, 1.5, 2.5))
print(float_not(1, 2, 3, 9, 0.0))
print(float_bool(1, 2, 3, 9, 1.0))
print(cmp_eq(1, 2, 3, 8, 2.5, 2.5))

# --- expect ---
# True
# True
# True
# True
# True
# False
