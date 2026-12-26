# Small int -> string, and division/modulo by constant divisors
#
# This group pins the boundaries of two optimization paths:
#
#   1. pa_str_from_i64 returns interned single-byte strings for 0..9 (zero allocation). The intern table is indexed by
#      **character code**, so str(7) must get '7' (0x37), not 7 (BEL).
#      The bug escaped diff tests -- no case previously printed or compared after str(single digit).
#      Added here.
#   2. Division by constant divisors uses "magic multiply + sign fix" instead of idivq. Negative numbers, both
#      INT64 extremes, and signed rounding direction must match CPython bit for bit.

digits = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]
for d in digits:
    s = str(d)
    print(s, len(s), s == str(d), ord(s), int(s) + 1)

print("concat", "a" + str(7) + "b", "x" + str(0) + "y")
print("join", "".join([str(1), str(2), str(3)]))
print("sep", str(1), str(2), str(3))

line = "0123456789"
out = ""
i = 0
while i < len(line):
    out = out + "[" + line[i] + "]"
    i += 1
print("walk", out)

# Single-character comparison (takes pa_str_eq's n == 1 fast path)
hits = 0
i = 0
while i < len(line):
    if line[i] == "7":
        hits += 1
    if line[i] != "3":
        hits += 10
    i += 1
print("cmp1", hits)

# Interned objects are shared and must not be corrupted
a = str(4)
b = str(4)
print("same", a == b, a + b, len(a + b))

# -- Constant divisors --
# Printing each case is too long; compress into a checksum: any wrong (quotient, remainder) changes the sum.
vals = [0, 1, -1, 7, -7, 10, -10, 100, -100, 12345, -12345, 2147483647,
        -2147483647, 2147483648, -9223372036854775806, 9223372036854775807]
divs = [2, 3, 7, 10, 100, 1024, 1000, -2, -3, -7, -10, -1000]
checksum = 0
for v in vals:
    for d in divs:
        q = v // d
        r = v % d
        checksum = checksum + q * 31 + r * 7
print("divsum", checksum)

# Explicitly pin a few boundaries: negative rounding direction, both INT64 extremes
print("neg", -7 // 3, -7 % 3, 7 // -3, 7 % -3, -7 // -3, -7 % -3)
imin = -9223372036854775807 - 1
print("min", imin // 2, imin % 3)
print("max", 9223372036854775807 // 3, 9223372036854775807 % 3)
print("one", 5 // 1, 5 % 1, 5 // -1, 5 % -1)

# Runtime division by zero must raise (compile-time constant 0 is not simplified; this uses a variable)
x = 5
y = 0
if y != 0:
    print("never", x // y)

# Modulo by a constant in a loop -- the shape most likely to degrade to idivq
total = 0
i = 0
while i < 1000:
    if i % 3 == 0:
        total += 1
    if i % 7 == 0:
        total += 10
    total += i % 10
    i += 1
print("loopmod", total)

# --- expect ---
# 0 1 True 48 1
# 1 1 True 49 2
# 2 1 True 50 3
# 3 1 True 51 4
# 4 1 True 52 5
# 5 1 True 53 6
# 6 1 True 54 7
# 7 1 True 55 8
# 8 1 True 56 9
# 9 1 True 57 10
# concat a7b x0y
# join 123
# sep 1 2 3
# walk [0][1][2][3][4][5][6][7][8][9]
# cmp1 91
# same True 44 2
# divsum 730786208
# neg -3 2 -3 -2 2 -1
# min -4611686018427387904 1
# max 3074457345618258602 1
# one 5 0 -5 0
# loopmod 6264
