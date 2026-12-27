# pyadamas: vect
# 2-lane vectorization regression for float subtraction reduction (s = s - expr) (phase B3):
#   * reduction recognition used to accept only BinKind::Add; this round allows float Sub (accumulator on the left),
#     emitting subsd in lane order (lane0 then lane1) -> bit-identical with scalar;
#   * int Sub reduction still conservatively goes scalar (the paddq path only covers addition; negation needs extra scratch);
#   * sqrt + subtraction reduction combination (the nbody energy inner shape) now vectorizes too;
#   * covers n=0/1/2/3/5/7 (including odd tails), negatives, shared expressions (FSCR copy extraction),
#     mixed magnitudes (rounding order must match scalar).
import math


def _case_sub(n: int) -> None:
    a = [0.25, 1.0, -2.25, 4.0, -6.25, 9.0, 12.25]
    s = 0.0
    for j in range(n):
        s = s - a[j]
    print(n, s)


def _case_sub_neg() -> None:
    a = [-0.5, 2.5, -3.5, 4.5, -5.5]
    s = 1.5
    for j in range(5):
        s = s - a[j]
    print(s)


def _case_sub_sqrt() -> None:
    a = [0.25, 1.0, 2.25, 4.0, 6.25, 9.0, 12.25, 16.0]
    e = 0.0
    for j in range(8):
        e = e - math.sqrt(a[j] * a[j])
    print(e)


def _case_sub_shared() -> None:
    a = [0.5, 1.5, -2.5, 3.5, 4.5]
    out = [0.0] * 5
    e = 0.0
    for j in range(5):
        x = a[j] * a[j]
        e = e - x
        out[j] = x
    print(e, out)


def _case_sub_mixmag() -> None:
    a = [1e-16, 1.0, 1e-16, 2.0, -3.0, 1e-16]
    s = 1.0
    for j in range(6):
        s = s - a[j]
    print(s)


def _case_int_sub() -> None:
    # int subtraction reduction: still scalar this round (the predicate only allows float); correctness only.
    a = [3, -1, 5, 2, 8, -4]
    t = 7
    for j in range(6):
        t = t - a[j]
    print(t)


_case_sub(0)
_case_sub(1)
_case_sub(2)
_case_sub(3)
_case_sub(5)
_case_sub(7)
_case_sub_neg()
_case_sub_sqrt()
_case_sub_shared()
_case_sub_mixmag()
_case_int_sub()

# --- expect ---
# 0 0.0
# 1 -0.25
# 2 -1.25
# 3 1.0
# 5 3.25
# 7 -18.0
# 4.0
# -51.0
# -41.25 [0.25, 2.25, 6.25, 12.25, 20.25]
# 0.9999999999999999
# -6
