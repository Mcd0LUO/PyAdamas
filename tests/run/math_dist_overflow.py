# math.dist must avoid intermediate overflow/underflow for large/small coordinates.
import math

print(math.dist([1e200, 0.0], [0.0, 0.0]))
print(math.dist([0.0, 0.0], [1e-200, 0.0]))
print(math.dist([3.0, 4.0], [0.0, 0.0]))
print(math.dist([3e200, 0.0], [0.0, 0.0]))
print(math.dist([0.0, 4e-200], [0.0, 0.0]))
print(math.dist([0.0, 0.0], [0.0, 0.0]))

# --- expect ---
# 1e+200
# 1e-200
# 5.0
# 3e+200
# 4e-200
# 0.0
