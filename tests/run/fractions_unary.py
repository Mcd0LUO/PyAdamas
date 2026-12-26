# fractions.Fraction unary operations (supports __neg__/__pos__/__abs__/__float__).
# Output matches CPython byte for byte.
from fractions import Fraction

a = Fraction(3, 4)
print(-a)
print(+a)
print(abs(Fraction(-3, 4)))
print(-Fraction(-3, 4))
print(float(Fraction(1, 2)))
print(a + -a)
print(a - a)
print(Fraction(-6, -8))

# --- expect ---
# -3/4
# 3/4
# 3/4
# 3/4
# 0.5
# 0
# 0
# 3/4
