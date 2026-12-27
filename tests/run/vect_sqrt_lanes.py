# pyadamas: vect
# General 2-lane vectorization regression for math.sqrt (phase B2):
#   * out[j]=sqrt(a[j]) / sqrt(a[j]^2+b[j]^2) / s+=sqrt(...) use 2-lane sqrtsd
#     (low/high lanes use sqrtsd each and movlhps to merge);
#   * a negative lane -> the guard jumps to the scalar tail: ValueError timing matches the scalar path,
#     never silently returning NaN;
#   * a map write or reduction write before sqrt -> the whole segment stays scalar (so adjacent lanes' writes/accumulations
#     do not leak when the guard exits to the scalar tail); those two segments pin correctness only.
# Each segment is a separate function to avoid same-name variable/parameter conflicts across segments; output compared with CPython.
import math


def _case_map() -> None:
    a = [0.25, 1.0, 2.25, 4.0, 6.25, 9.0, 12.25, 16.0]
    out = [0.0] * 8
    for j in range(8):
        out[j] = math.sqrt(a[j])
    print(out)


def _case_dist() -> None:
    a = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
    b = [1.0, 1.0, 2.0, 2.0, 3.0, 3.0, 4.0, 4.0]
    out = [0.0] * 8
    for j in range(8):
        out[j] = math.sqrt(a[j] * a[j] + b[j] * b[j])
    print(out)


def _case_reduce() -> None:
    a = [0.25, 1.0, 2.25, 4.0, 6.25, 9.0, 12.25, 16.0]
    s = 0.0
    for j in range(8):
        s = s + math.sqrt(a[j] * a[j])
    print(s)


def _case_temp_slot() -> None:
    a = [1.0, 4.0, 9.0, 16.0, 25.0, 36.0, 49.0, 64.0]
    out = [0.0] * 8
    for j in range(8):
        d = a[j] * a[j]
        out[j] = math.sqrt(d) + 0.5
    print(out)


def _case_negative() -> None:
    a = [1.0, 4.0, -1.0, 9.0]
    out = [0.0] * 4
    try:
        for j in range(4):
            out[j] = math.sqrt(a[j])
        print("no error", out)
    except ValueError:
        print("caught")


def _case_store_before_sqrt() -> None:
    # map write before sqrt: must stay scalar (otherwise out[3] of the adjacent lane leaks when the guard exits).
    a = [1.0, 4.0, -1.0, 9.0]
    out = [0.0] * 4
    out2 = [0.0] * 4
    try:
        for j in range(4):
            out[j] = a[j] + 1.0
            out2[j] = math.sqrt(a[j])
        print("no error")
    except ValueError:
        print("caught", out)


def _case_reduce_then_sqrt() -> None:
    # sqrt after a reduction write: must stay scalar (guard exit would accumulate twice).
    a = [0.25, 1.0, 2.25, 4.0]
    out = [0.0] * 4
    s = 0.0
    for j in range(4):
        s = s + a[j]
        out[j] = math.sqrt(a[j] * a[j])
    print(s, out)


_case_map()
_case_dist()
_case_reduce()
_case_temp_slot()
_case_negative()
_case_store_before_sqrt()
_case_reduce_then_sqrt()

# --- expect ---
# [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
# [1.4142135623730951, 2.23606797749979, 3.605551275463989, 4.47213595499958, 5.830951894845301, 6.708203932499369, 8.06225774829855, 8.94427190999916]
# 51.0
# [1.5, 4.5, 9.5, 16.5, 25.5, 36.5, 49.5, 64.5]
# caught
# caught [2.0, 5.0, 0.0, 0.0]
# 7.5 [0.25, 1.0, 2.25, 4.0]
