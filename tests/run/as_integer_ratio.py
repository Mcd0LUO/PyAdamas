# int/float.as_integer_ratio() and conjugate(): previously missing in lowering,
# fell through to the end fallback and silently returned None (printed 0).
print((5).as_integer_ratio())
print((2.5).as_integer_ratio())
print((0.1).as_integer_ratio())
print((-3).as_integer_ratio())
print((-0.5).as_integer_ratio())
print((2).conjugate(), (2.5).conjugate())

# --- expect ---
# (5, 1)
# (5, 2)
# (3602879701896397, 36028797018963968)
# (-3, 1)
# (-1, 2)
# 2 2.5
