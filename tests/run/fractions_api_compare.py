# fractions common API comparison (same-shape CPython 3.14 script, byte-for-byte 0 diff)
# Unsupported from str / from float / limit_denominator are in the historical stdlib gap record.
# fractions common API comparison (same-shape CPython 3.14 script)
from fractions import Fraction

print("init", Fraction(1, 3), Fraction(2, 4), Fraction(-3, 6), Fraction(5, 1))
a = Fraction(1, 3)
b = Fraction(1, 6)
print("add", a + b)
print("sub", a - b)
print("mul", a * b)
print("div", a / b)
print("cmp", a == b, a < b, a > b, a <= b, a >= b, a == Fraction(2, 6))
print("str", str(a), repr(a))
print("nd", a.numerator, a.denominator)
print("int", Fraction(7, 7).is_integer(), a.is_integer())

# --- expect ---
# init 1/3 1/2 -1/2 5
# add 1/2
# sub 1/6
# mul 1/18
# div 2
# cmp False False True False True True
# str 1/3 Fraction(1, 3)
# nd 1 3
# int True False
