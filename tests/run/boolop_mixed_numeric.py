# and/or with int|float mixed: the result slot type is the joined float, so operands must be converted
# before storing. It used to store the raw machine word: -O0 printed garbage doubles like 4.4e-323,
# -O2 constant-folded to movq $9, %xmm8 (immediate into xmm), and the assembler failed.
# Note: a **return slot annotated float** converts integer operands to double, so 9 shows as 9.0,
# the documented 'annotation/static slot decides display type' contract in the compatibility doc.
# But expressions with no annotation and no static slot (the last line below) are **dynamic**:
# in CPython (0.0 or 9) is int 9 and (0.0 or 9) * 2 == 18 (not 18.0).
# Before 0.672 pa inferred it as float and printed 18.0 -- inconsistent with CPython, fixed.

def truthy_float_int() -> float:
    return 1.5 or 9

def falsy_float_int() -> float:
    return 0.0 or 9

def falsy_int_float() -> float:
    return 0 or 9.5

def falsy_float_zero() -> float:
    return 0.0 or 0

print(truthy_float_int())
print(falsy_float_int())
print(falsy_int_float())
print(falsy_float_zero())
print((1.5 or 9) * 2, (0.0 or 9) * 2)
# --- expect ---
# 1.5
# 9.0
# 9.5
# 0.0
# 3.0 18
