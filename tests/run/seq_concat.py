# list / tuple concatenation: `[1, 2] + [3]` and `(1,) + (2,)`.
#
# Previously raised `operator '+' on 'list[int]' is not supported by the code generator yet`
# -- yet this is one of the most common list operations.
#
# Implementation follows dict's `|` (PEP 584): `ListCopy(left)` then `ListExtend(right)`,
# returning a **new** sequence (CPython semantics, original unchanged). tuple and list have the same runtime representation,
# so they share the same path; only the result type is tuple.
a = [1, 2]
b = [3]
c = a + b
print(c, a, b)

# Chained + and empty list
print((a + b) + [4])
empty: list[int] = []
print(empty + a + b)

# += is in-place extend (already supported)
a += [9]
print(a)

# tuple concatenation
print((1, 2) + (3,))
print((1,) + (2, 3))
print((1, 2) + ())

# String lists with different element types
print(['x'] + ['y', 'z'])

# --- expect ---
# [1, 2, 3] [1, 2] [3]
# [1, 2, 3, 4]
# [1, 2, 3]
# [1, 2, 9]
# (1, 2, 3)
# (1, 2, 3)
# (1, 2)
# ['x', 'y', 'z']
