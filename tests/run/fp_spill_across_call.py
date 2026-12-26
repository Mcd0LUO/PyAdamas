# Floating-point accumulator clobbered across a call (silent miscompile).
#
# Previously: after promoting float locals to xmm8-15, call sites only spilled slots
# "still read after this round". gen_load_slot emits no instruction for single-use loads (aliases vreg
# directly to slot register), so in s = s + f(x) the load is before the call and the actual readsd is
# after it; slot-level liveness thought the call site need not save -- callee (also promoting to
# xmm8-15) clobbered the accumulator, silently wrong. O0 (no promotion) correct, O1/O2 wrong,
# so difftest missed it too.
#
# Fix: the use point of an aliased load also counts as a read of the slot register; mask is set
# from before the use point to after the last store. This case compares with CPython, O0/O1/O2 all match.

# 1) minimal shape: recursive callee (not inlined, call always happens)
def g(a: float, b: float) -> float:
    if a <= 0.0:
        return b
    return g(a - 1.0, b * 1.5) + 0.25

def acc(n: int) -> float:
    s: float = 0.0
    for i in range(n):
        s = s + g(float(i), 1.0)
    return s

print(acc(0))          # 0.0
print(acc(1))          # 1.0
print(acc(5))          # 15.6875
print(acc(9))          # 266.2578125

# 2) original report: 4x4 cofactor expansion (list return + float return calls around accumulator)
def det3(m: list[float]) -> float:
    a: float = m[0]
    b: float = m[1]
    c: float = m[2]
    d: float = m[3]
    e: float = m[4]
    f: float = m[5]
    g3: float = m[6]
    h: float = m[7]
    i: float = m[8]
    return a * (e * i - f * h) - b * (d * i - f * g3) + c * (d * h - e * g3)

def minor(m: list[float], n: int, row: int, col: int) -> list[float]:
    out: list[float] = []
    for i in range(n):
        if i == row:
            continue
        for j in range(n):
            if j == col:
                continue
            out.append(m[i * n + j])
    return out

def det4(m: list[float]) -> float:
    s: float = 0.0
    for j in range(4):
        sign: float = 1.0 if j % 2 == 0 else -1.0
        sub: list[float] = minor(m, 4, 0, j)
        s += sign * m[j] * det3(sub)
    return s

ident: list[float] = [1.0, 0.0, 0.0, 0.0,
                      0.0, 1.0, 0.0, 0.0,
                      0.0, 0.0, 1.0, 0.0,
                      0.0, 0.0, 0.0, 1.0]
diag: list[float] = [1.0, 0.0, 0.0, 0.0,
                     0.0, 2.0, 0.0, 0.0,
                     0.0, 0.0, 3.0, 0.0,
                     0.0, 0.0, 0.0, 4.0]
m4: list[float] = [1.0, 2.0, 3.0, 4.0,
                   5.0, 6.0, 7.0, 8.0,
                   9.0, 10.0, 11.0, 12.0,
                   13.0, 14.0, 15.0, 17.0]
print(det4(ident))     # 1.0
print(det4(diag))      # 24.0
print(det4(m4))        # 0.0
print(minor(m4, 4, 0, 1))
print(det3(minor(m4, 4, 0, 1)))

# 3) accumulator read in if/else branches, call outside branches: mask must cover both blocks
def pick(x: float, y: float) -> float:
    if x <= 0.0:
        return y * 2.0
    return pick(x - 1.0, y + 1.0)

def acc_branchy(n: int) -> float:
    s: float = 0.0
    for i in range(n):
        t: float = pick(float(i % 3), 0.5)
        if i % 2 == 0:
            s = s + t
        else:
            s = s - t * 0.5
    return s

print(acc_branchy(6))

# 4) two calls in the same block, accumulator used only at the end (tightest Heisenbug shape)
def h1(x: float) -> float:
    a: float = x * 1.5
    b: float = a + 2.25
    c: float = b * 0.75
    return c - a

def h2(x: float) -> float:
    if x >= 3.0:
        return h1(x) * 2.0
    return h1(x + 1.0) + h2(x + 1.0)

def tight(n: int) -> float:
    s: float = 0.0
    for i in range(n):
        s = s + h1(float(i)) * h2(float(i % 4))
    return s

print(tight(3))
print(tight(7))

# 5) accumulator also stored to stack (cross-block exit) then used: bits after store still correct
def mixed(n: int) -> float:
    s: float = 0.0
    k: float = 1.0
    for i in range(n):
        s = s + k * h1(float(i))
        if s > 100.0:
            s = s / 10.0
        k = k * 1.5
    return s

print(mixed(8))

# 6) integer accumulator control (callee-saved GPR, unrelated, pins unchanged behavior)
def gi(a: int, b: int) -> int:
    if a <= 0:
        return b
    return gi(a - 1, b * 3) + 1

def acc_int(n: int) -> int:
    s: int = 0
    for i in range(n):
        s = s + gi(i, 1)
    return s

print(acc_int(6))
# --- expect ---
# 0.0
# 1.0
# 15.6875
# 83.88671875
# 1.0
# 24.0
# 0.0
# [5.0, 7.0, 8.0, 9.0, 11.0, 12.0, 13.0, 15.0, 17.0]
# -8.0
# 4.5
# 11.671875
# 11.6015625
# -15.23583984375
# 379
