# divmod on big: matches CPython (a // b, a % b).
# Previously check reported divmod() with big is not supported; now uses pa_big_floordiv/
# pa_big_mod; signs, floor rounding, and division by zero match CPython.
a: big = 1180591620717411303424
b: big = 9223372036854775808
print(divmod(a, 7))
print(divmod(-a, 7))
print(divmod(a, -7))
print(divmod(7, a))
print(divmod(b, 3))
print(divmod(a, b))
print(divmod(a, a))

# Mixed int and big, compared with true division and two-arg mod
q, r = divmod(a, 5)
print(q, r, q * 5 + r == a)
print(a // 5, a % 5)

try:
    divmod(a, 0)
except ZeroDivisionError:
    print("ZeroDivisionError")
# --- expect ---
# (168655945816773043346, 2)
# (-168655945816773043347, 5)
# (-168655945816773043347, -5)
# (0, 7)
# (3074457345618258602, 2)
# (128, 0)
# (1, 0)
# 236118324143482260684 4 True
# 236118324143482260684 4
# ZeroDivisionError
