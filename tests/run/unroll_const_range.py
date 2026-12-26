# Semantic regression for constant trip-count loop unrolling (PYADAMAS_UNROLL_CONST).
#
# Matching shapes (range LO/HI/STEP all compile-time constants, trip<=8, body contains a nested loop)
# are unrolled into straight-line code; non-matching ones (dynamic bound, large trip, break, innermost loop) use the original
# loop. Covers each unrolled path and the paths the heuristic must reject; output must match CPython.

# 1) Basic ascending: uses i in the body, value of i after the loop
s = 0
for i in range(5):
    s += i
print(s, i)

# 2) Constant start
s = 0
for i in range(2, 7):
    s += i
print(s, i)

# 3) Empty range (0 iterations: not unrolled, loop variable not read)
n = 0
for i in range(10, 3):
    n += 1
print(n)

# 4) Negative step
s = 0
for i in range(5, 0, -1):
    s += i
print(s, i)

# 5) Positive step 2
s = 0
for i in range(0, 10, 2):
    s += i
print(s, i)

# 6) Negative step 3
s = 0
for i in range(10, 0, -3):
    s += i
print(s, i)

# 7) trip exactly 8 / over 8 (latter not unrolled)
s = 0
for i in range(8):
    s += i
print(s, i)
s = 0
for i in range(12):
    s += i
print(s, i)

# 8) Loop variable reassigned in the body: does not affect iteration
s = 0
for i in range(3):
    s += i
    i = 100
print(s, i)

# 9) continue
s = 0
for i in range(6):
    if i % 2 == 0:
        continue
    s += i
print(s, i)

# 10) for-else (else runs on normal completion)
s = 0
for i in range(4):
    s += i
else:
    s += 100
print(s, i)

# 11) Nested constant loops
s = 0
for i in range(3):
    for j in range(4):
        s += i * j
print(s, i, j)

# 12) Outer constant loop + inner break (inner not unrolled, outer as usual)
s = 0
for i in range(3):
    for j in range(5):
        if j == 2:
            break
        s += i + j
print(s, i, j)

# 13) raise in the body: exception timing same as before unrolling
try:
    s = 0
    for i in range(5):
        if i == 3:
            raise ValueError("boom")
        s += i
except ValueError as e:
    print("caught", e)

# 14) append in the body (call with side effects)
xs = []
for i in range(5):
    xs.append(i * i)
print(xs)

# 15) Constant index read/write
a = [10, 20, 30, 40, 50]
s = 0
for i in range(5):
    s += a[i]
    a[i] = a[i] + 1
print(s, a)

# 16) Constant-trip while loops (same heuristic: constant start + constant step)
i = 0
s = 0
while i < 4:
    s += i
    i += 1
print(s, i)

# --- expect ---
# 10 4
# 20 6
# 0
# 15 1
# 20 8
# 22 1
# 28 7
# 66 11
# 3 100
# 9 5
# 106 3
# 18 2 3
# 9 2 2
# caught boom
# [0, 1, 4, 9, 16]
# 150 [11, 21, 31, 41, 51]
# 6 4
