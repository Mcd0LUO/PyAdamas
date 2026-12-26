# Float slot-to-slot move: SSE movsd does not support memory-to-memory.
# Previously move_fp emitted movsd mem, mem when both source and dest were stack slots; the assembler reported
# "operand size mismatch" and the whole file failed to assemble (compile failure, not runtime).
# Trigger: the same variable is first inferred/assigned float, then moved slot-to-slot in a hot loop.

# Unannotated variables must not switch representation int->float (silent wrong values); annotate explicitly here.
best: float = 10 ** 9
d = 1.5
if d < best:
    best = d
print(best)


# Repeated int -> float slot moves in a loop
def narrow(n: int) -> float:
    smallest = 1e9
    i: int = 0
    while i < n:
        x = float(i)
        if x < smallest:
            smallest = x
        i = i + 1
    return smallest


print(narrow(5))


# int/float mixed then compared
def mixed(a: int, b: float) -> float:
    m: float = 10 ** 9
    if b < m:
        m = b
    if a < m:
        m = float(a)
    return m


print(mixed(3, 7.5))

# --- expect ---
# 1.5
# 0.0
# 3.0
