# Fraction.__float__ handles numerators/denominators beyond float range.
from fractions import Fraction

N: big = 10 ** 400
D: big = 10 ** 399
P: big = 2 ** 1500
Q: big = 2 ** 2000
print(float(Fraction(N, D)))
print(float(Fraction(N, N)))
print(float(Fraction(1, N)))
print(float(Fraction(-N, N)))
print(float(Fraction(N, 3 * D)))
print(float(Fraction(P, Q)) == 2.0 ** -500)
try:
    float(Fraction(N, 1))
    print("no overflow")
except OverflowError:
    print("overflow")

# --- expect ---
# 10.0
# 1.0
# 0.0
# -1.0
# 3.3333333333333335
# True
# overflow
