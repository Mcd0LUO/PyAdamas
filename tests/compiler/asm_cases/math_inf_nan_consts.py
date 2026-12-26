# math.inf/math.nan constants (IR "inf"/"nan", asm bit patterns).
import math

print(math.isinf(math.inf), math.isinf(-math.inf))
print(math.isnan(math.nan))
print(math.inf > 1.0e308, -math.inf < 0.0)
