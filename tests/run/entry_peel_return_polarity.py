# Two polarities of ENTRY_PEEL fast return block: return block in true branch (jl) or false branch (jge).
# Regression: false-branch form always emitted jl; -O2 miscompiled "return n when n >= 0" into "return n when n < 0"
# (-8 should be 8, silently output -8). Function values in a list force indirect calls so no inlining.
def absv(n: int) -> int:
    if n < 0:
        return -n
    return n

def pick(n: int) -> int:
    if n < 0:
        return n
    return n * 3

def clamp(n: int) -> int:
    if n < 5:
        return n
    return n - 1

def bump(n: int) -> int:
    if n < 5:
        return n + 1
    return n

fns = [absv, pick, clamp, bump]
vals = [-10, -5, -1, 0, 1, 4, 5, 6, 10]
for fn in fns:
    row = []
    for v in vals:
        row.append(fn(v))
    print(row)

# --- expect ---
# [10, 5, 1, 0, 1, 4, 5, 6, 10]
# [-10, -5, -1, 0, 3, 12, 15, 18, 30]
# [-10, -5, -1, 0, 1, 4, 4, 5, 9]
# [-9, -4, 0, 1, 2, 5, 5, 6, 10]
