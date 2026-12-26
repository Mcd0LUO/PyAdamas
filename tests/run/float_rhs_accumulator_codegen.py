# Codegen regression for binary ops with the accumulator as **right operand** (float promoted slot + in-place op aliasing):
#   Previously -O1/-O2 emitted `s = a[j] - s` as
#       movsd a[j] -> %xmm_s ; subsd %xmm_s, %xmm_s   -> always 0
#   (-O0 was correct because it does not use the "load into target register and compute in place" fast path).
#   Root cause: the fast path overwrote the promoted-slot register holding the right operand while loading the left operand.
#   Covers float/int +/-, *, /, mixed `a[j]*2 + s`, n=0/1/2/3, while form,
#   and the control case where the left operand is the accumulator (`s = s - a[j]`, always correct).
#   After the fix -O0/-O1/-O2 outputs must match and be byte-identical to CPython.


def f_sub(a: list[float], n: int) -> float:
    s = 1.0
    for j in range(n):
        s = a[j] - s
    return s


def f_add(a: list[float], n: int) -> float:
    s = 1.0
    for j in range(n):
        s = a[j] + s
    return s


def f_mul(a: list[float], n: int) -> float:
    s = 1.5
    for j in range(n):
        s = a[j] * s
    return s


def f_div(a: list[float], n: int) -> float:
    s = 2.0
    for j in range(n):
        s = a[j] / s
    return s


def f_mixed(a: list[float], n: int) -> float:
    s = 1.0
    for j in range(n):
        s = a[j] * 2.0 + s
    return s


def f_while(a: list[float], n: int) -> float:
    s = 1.0
    j = 0
    while j < n:
        s = a[j] - s
        j = j + 1
    return s


def f_int_add(a: list[int], n: int) -> int:
    s = 1
    for j in range(n):
        s = a[j] + s
    return s


def f_int_sub(a: list[int], n: int) -> int:
    s = 1
    for j in range(n):
        s = a[j] - s
    return s


a = [0.25, 1.0, -2.25]
b = [-0.5, 2.5, -3.5]
ai = [3, -1, 5]

for n in (0, 1, 2, 3):
    print("f", n, f_sub(a, n), f_add(a, n), f_mul(a, n), f_div(a, n))
    print("g", n, f_mixed(a, n), f_while(a, n))
    print("h", n, f_int_add(ai, n), f_int_sub(ai, n))
    print("b", n, f_sub(b, n), f_add(b, n))

# Control: accumulator as left operand (always correct; guard against breaking it)
s = 1.0
for j in range(3):
    s = s - a[j]
print("lhs", s)

# Top-level (global slot) version: also correct before the fix
t = 1.0
for j in range(3):
    t = a[j] - t
print("global", t)

# --- expect ---
# f 0 1.0 1.0 1.5 2.0
# g 0 1.0 1.0
# h 0 1 1
# b 0 1.0 1.0
# f 1 -0.75 1.25 0.375 0.125
# g 1 1.5 -0.75
# h 1 4 2
# b 1 -1.5 0.5
# f 2 1.75 2.25 0.375 8.0
# g 2 3.5 1.75
# h 2 3 -3
# b 2 4.0 3.0
# f 3 -4.0 0.0 -0.84375 -0.28125
# g 3 -1.0 -4.0
# h 3 8 8
# b 3 -7.5 -0.5
# lhs 2.0
# global -4.0
