# R47 B04：math.inf/math.nan 常量（IR "inf"/"nan"，asm 位模式）。
import math

print(math.isinf(math.inf), math.isinf(-math.inf))
print(math.isnan(math.nan))
print(math.inf > 1.0e308, -math.inf < 0.0)
