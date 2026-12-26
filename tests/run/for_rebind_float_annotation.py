# An explicitly annotated for target must keep its annotated type on rebinding (P0-1, historical design notes 4.1).
#
# Historical behavior: `x: float = 0.0; for x in [1, 2]: print(x)` in the selfhost frontend had the annotation
# overwritten by the int binding of the for target, so x degraded to int and printed 1/2 instead of 1.0/2.0 (silent wrong value).
#
# Parity rule: pyadamas documented semantics (for_rebind_slot_types.py) -- **explicitly annotated**
# for targets convert by element type (int element written into float slot -> 1.0/2.0). CPython does not do this
# conversion (prints 1/2); this pins the pyadamas/C++ rule, not CPython's.
# Unannotated targets keep the element type and do not allow int<->float representation changes (u is int only).
# Output is plain int/float text, no wall clock, no pointers, byte-comparable.

x: float = 0.0
for x in [1, 2]:
    print(x)

v: float = 0.0
for v in [1, 2, 1.5]:
    print(v)

for u in [1, 2]:
    pass
print(u)

# --- expect ---
# 1.0
# 2.0
# 1.0
# 2.0
# 1.5
# 2
