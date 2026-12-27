# The unknown path of `len()` on a scalar (P0 crash fix).
#
# It used to be a **process segfault**: an unannotated parameter has static type unknown and `len` lowering emitted `IrOp::Len` directly,
# which dereferenced the operand as a heap object -- `h(7)` read address 0x7, rc=139 (uncatchable).
#
# Fix: with an unknown receiver type, use runtime `pa_any_len` (probe the heap tag first, raise TypeError for non-heap or no `__len__`).
# Hot paths with known container types are unaffected (still `IrOp::Len`).


def h(x):
    return len(x)


print(h([1, 2]))
print(h('abc'))
print(h({'a': 1}))

try:
    print(h(7))
except TypeError as e:
    print('TypeError:', e)


def g(x: object) -> int:
    return len(x)


print(g('abcd'))
print(g([1, 2, 3]))

# --- expect ---
# 2
# 3
# 1
# TypeError: object of type 'int' has no len()
# 4
# 3
