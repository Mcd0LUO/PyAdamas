# List self-cycle / aliasing / clear RC and destruction (P0 list #8/#3, 204/487 family).
#
# Historical behavior: the selfhost frontend had RC mismatches (SIGSEGV / refcount decrement on a freed object)
# with a self-referential list (a.append(a)) + aliasing (b = [a, a]) + clear combinations. The C++ artifact printed normally.
# This case prints only lengths and elements, no addresses or wall clock. Output matches CPython 3.14
# byte for byte.

def build() -> None:
    a: list[object] = []
    a.append(1)
    a.append("s" + "x")
    a.append(a)
    print(len(a), a[0], a[1], len(a[2]))
    b = [a, a]
    print(len(b), len(b[0]), len(b[1]))
    a.clear()
    print(len(a), len(b), len(b[0]))


build()

# --- expect ---
# 3 1 sx 3
# 2 3 3
# 0 2 0
