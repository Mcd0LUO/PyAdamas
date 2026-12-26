# Append-fill idiom: while i < n: xs.append(v); i += 1 -> one pa_list_fill.
#
# Coverage: constant / loop-invariant fill, append after existing elements, float lists, local list in functions,
# zero iterations (body must not be evaluated), i += 1 / i = 1 + i / increment-first forms,
# AVX2 tail boundary lengths, alias visibility, i == n after the loop; and mismatching shapes
# that fall back to the generic loop (value depends on i, step 2, <=, while-else, heap elements, multi-statement
# body, length change inside the loop; per-iteration fresh heap values are covered in append_fill_heap.py).


def build_const(n: int) -> list:
    xs: list[int] = []
    i = 0
    while i < n:
        xs.append(3)
        i = i + 1
    return xs


def build_param(n: int, v: int) -> list:
    xs: list[int] = []
    i = 0
    while i < n:
        xs.append(v)
        i += 1
    return xs


def build_float(n: int) -> list:
    fs: list[float] = []
    i = 0
    while i < n:
        fs.append(0.5)
        i = i + 1
    return fs


def build_from_one(n: int) -> list:
    xs: list[int] = []
    i = 0
    while i < n:
        xs.append(-7)
        i = 1 + i
    return xs


def build_inc_first(n: int) -> list:
    xs: list[int] = []
    i = 0
    while i < n:
        i = i + 1
        xs.append(5)
    return xs


def preexisting(n: int) -> list:
    xs: list[int] = [7, 8]
    i = 0
    while i < n:
        xs.append(9)
        i = i + 1
    return xs


print('const', len(build_const(5003)), sum(build_const(5003)))
print('param', len(build_param(9, 4)), sum(build_param(9, 4)))
print('float', len(build_float(6)), sum(build_float(6)), build_float(3)[0])
print('one', len(build_from_one(5)), sum(build_from_one(5)))
print('incfirst', len(build_inc_first(7)), sum(build_inc_first(7)))
p = preexisting(4)
print('pre', len(p), sum(p), p[0], p[1], p[2], p[5])

# Tail boundary lengths: AVX2 32-element main loop + 4-lane + scalar tail must all be correct.
for n in [0, 1, 2, 3, 4, 5, 7, 8, 9, 16, 31, 32, 33, 35, 63, 65]:
    xs: list[int] = []
    i = 0
    while i < n:
        xs.append(11)
        i = i + 1
    total = 0
    k = 0
    while k < len(xs):
        total = total + xs[k]
        k = k + 1
    print('tail', n, len(xs), total, i)

# Zero iterations: the original loop does not run and the body (including 1 // d) must not be evaluated once.
d = 0
i = 5
n = 3
zs: list[int] = []
while i < n:
    zs.append(1 // d)
    i = i + 1
print('zero', i, len(zs), zs)

# After the loop i must equal n (i is used again later).
i = 0
n = 40
ys: list[int] = []
while i < n:
    ys.append(2)
    i = i + 1
print('after', i, n, len(ys), sum(ys))

# Aliasing: batch fill writes the same list object.
xs2: list[int] = []
alias = xs2
i = 0
while i < 17:
    xs2.append(2)
    i += 1
print('alias', len(alias), sum(alias))

# -- Mismatching shapes: must fall back to the generic loop with unchanged behavior --

# Value depends on the loop variable.
dep: list[int] = []
i = 0
while i < 6:
    dep.append(i * i)
    i = i + 1
print('dep', len(dep), sum(dep))

# Step 2 (trip count is not n - i0).
step2: list[int] = []
i = 0
while i < 10:
    step2.append(1)
    i = i + 2
print('step2', len(step2), sum(step2))

# <= condition.
le: list[int] = []
i = 0
while i <= 4:
    le.append(1)
    i = i + 1
print('le', len(le))

# while-else.
we: list[int] = []
i = 0
while i < 3:
    we.append(1)
    i = i + 1
else:
    print('else ran', len(we))

# Heap elements (str constants): now takes the batch-fill fast path; output must match element-wise.
ss: list[str] = []
i = 0
while i < 4:
    ss.append('ab')
    i = i + 1
print('str', len(ss), ss[0], ss[3])

# Multi-statement loop body (extra append to another list).
multi: list[int] = []
extra: list[int] = []
i = 0
while i < 5:
    multi.append(1)
    i = i + 1
    extra.append(0)
print('multi', len(multi), len(extra))

# Length of the same list changes inside the loop (two appends).
twice: list[int] = []
i = 0
while i < 4:
    twice.append(1)
    twice.append(2)
    i = i + 1
print('twice', len(twice), sum(twice))

# Loop inside try (does not match when cleanups are non-empty; zero-cost EH mode allows the match, same result).
try:
    ts: list[int] = []
    i = 0
    while i < 5:
        ts.append(1)
        i = i + 1
    print('try', len(ts), sum(ts))
except Exception:
    print('try-exc')
# Value is a module-level name / pure expression; bound N is a pure expression (n + 2).
K = 42
M = 5
gk: list[int] = []
i = 0
while i < M + 2:
    gk.append(K + 1)
    i = i + 1
print('globexpr', len(gk), sum(gk), i)

# --- expect ---
# const 5003 15009
# param 9 36
# float 6 3.0 0.5
# one 5 -35
# incfirst 7 35
# pre 6 51 7 8 9 9
# tail 0 0 0 0
# tail 1 1 11 1
# tail 2 2 22 2
# tail 3 3 33 3
# tail 4 4 44 4
# tail 5 5 55 5
# tail 7 7 77 7
# tail 8 8 88 8
# tail 9 9 99 9
# tail 16 16 176 16
# tail 31 31 341 31
# tail 32 32 352 32
# tail 33 33 363 33
# tail 35 35 385 35
# tail 63 63 693 63
# tail 65 65 715 65
# zero 5 0 []
# after 40 40 40 80
# alias 17 34
# dep 6 55
# step2 5 5
# le 5
# else ran 3
# str 4 ab ab
# multi 5 5
# twice 8 12
# try 5 5
# globexpr 7 301 7
