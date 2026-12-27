# `sorted(key=abs)` dispatch.
#
# Builtin functions have no closure object and cannot be called like user functions; `len` was special-cased long ago,
# `abs` previously reported `sorted() 'key' does not support the builtin 'abs'`.
# Now special-cased the same way: integers use `AbsI64`, floats use `MathFabs`, key type follows element type.
print(sorted([-3, 1, -2]))
print(sorted([-3, 1, -2], key=abs))
print(sorted([-1.5, 0.5, -2.5], key=abs))
print(sorted(['bb', 'a', 'ccc'], key=len))
print(sorted([-3, 1, -2], key=abs, reverse=True))
print(sorted([-10, 2, -3, 4], key=abs))

# --- expect ---
# [-3, -2, 1]
# [1, -2, -3]
# [0.5, -1.5, -2.5]
# ['a', 'bb', 'ccc']
# [-3, -2, 1]
# [2, -3, 4, -10]
