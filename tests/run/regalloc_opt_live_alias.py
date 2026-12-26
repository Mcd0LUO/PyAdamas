# Register allocation optimization suite: live values, read-only aliases, exception/generator/vthread interaction
# Sections: live values across calls, read-only slot aliases, exception/generator/vthread interaction

# -- Live values across calls --

# RA_OPT P1 regression (PYADAMAS_RA_OPT): promote same-block values live across calls to callee-saved.
# In cross, t=add1(a) stays live across the mul2(b) call -- a P1 candidate (non-recursive, pure win).
# Self-recursive fib: the guard skips promotion for the whole function (leaf calls pay push/pop tax with negative net gain;
# flag-on/off output must both be correct).
def add1(x: int) -> int:
    return x + 1


def mul2(x: int) -> int:
    return x * 2


def cross(a: int, b: int) -> int:
    t = add1(a)
    u = mul2(b)
    return t + u


def fib(n: int) -> int:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)


s = 0
for i in range(20):
    s += cross(i, i * 3)
print(s)
print(fib(20))

# -- Read-only slot aliases --

# RA_OPT P2 regression (PYADAMAS_RA_OPT): read-only slot load aliasing.
# In ro, row/n are read-only: LICM-hoisted copies alias the slot register (nqueens shape).
# In rw, n is reassigned midway -- must never alias (must read the new value 107).
# Read-only param depth stays live across recursive calls (callee-saved is safe across calls).
def ro(row: int, n: int, xs: list[int]) -> int:
    total = 0
    for c in range(n):
        if xs[c] == 0:
            total += row + c
            total += row - c + n
    return total


def rw(n: int) -> int:
    t = 0
    for i in range(n):
        t += n
    n = n + 100
    for i in range(3):
        t += n
    return t


xs = []
for i in range(12):
    xs.append(i % 3)
print(ro(5, 12, xs))
print(rw(7))


def depth(r: int, n: int) -> int:
    if r == n:
        return r
    return depth(r + 1, n) + r


print(depth(0, 9))

# -- Exception / generator / vthread interaction --

# RA_OPT correctness gate regression: under exception unwinding / generator suspension / vthread switch
# callee-saved save/restore. has_handlers / gen_ functions skip promotion entirely (existing gate),
# and read-only param copies aliased in normal functions must be correct across calls/suspensions.
def gen(n: int):
    acc = 0
    for i in range(n):
        acc += i
        yield acc


for x in gen(6):
    print(x)


def risky(n: int) -> int:
    t = 0
    for i in range(n):
        try:
            if i == 3:
                raise ValueError("x")
            t += i
        except ValueError:
            t += 100
    return t


print(risky(6))


def holder(ch, row: int, n: int):
    s = 0
    for c in range(n):
        s += row + c
    ch.send(s)
    ch.recv()
    print("vt", s, row, n)


ch = make_chan(int, 0)
h = go holder(ch, 7, 5)
v = ch.recv()
ch.send(1)
join(h)
print("done", v)

# --- expect ---
# 1350
# 6765
# 88
# 370
# 45
# 0
# 1
# 3
# 6
# 10
# 15
# 112
# vt 45 7 5
# done 45
