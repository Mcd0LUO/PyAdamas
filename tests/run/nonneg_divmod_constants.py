# Constant-divisor division/modulo for non-negative dividends (unsigned magic path) regression.
#
# Lowering tags vregs provably non-negative (non-negative constants / len / non-negative slot loads /
# and/shr/mod propagation); a range loop with provably non-negative start and step 1 tags the counter
# and loop variable. With a non-negative dividend and a positive constant divisor, division/modulo take the unsigned magic path
# (saving |x| and sign restoration; power-of-two mod degrades to one AND). Pins equivalence:
#   1. normal loop i%3 / i%7 / i//3 / i//7 / i%8 / i//8;
#   2. negative start still takes the signed path; writing a negative value in the body invalidates the hint;
#   3. step 2 / while / use outside the loop are not tagged;
#   4. INT64_MAX boundary (unsigned magic must not overflow);
#   5. negative/variable divisors take the original path;
#   6. nested same-name variables, combined hints (inner start comes from an outer loop variable);
#   7. and/shr/mod propagation; works in generators.

IMAX = 9223372036854775807

s = 0
for i in range(200):
    s += i % 3 + i % 7 + i // 3 + i // 7 + i % 8 + i // 8
print("loop", s)

s = 0
for i in range(-10, 10):
    s += i % 3 + i // 3 + i % 8 + i // 8
print("negstart", s)

s = 0
for i in range(10):
    i = -5
    s += i % 3 + i // 3
print("reassign", s)

s = 0
for i in range(0, 20, 2):
    s += i % 3 + i // 3
print("step2", s)

s = 0
i = 0
while i < 10:
    s += i % 3
    i += 1
print("while", s)

for i in range(5):
    pass
print("after", i % 3, i // 3)

# Print item by item: the running sum would overflow int64 (pyadamas addition wraparound is existing semantics,
# not what this case pins); each boundary value itself fits in int64.
out = []
for i in range(IMAX - 4, IMAX):
    out.append((i % 3, i % 7, i // 3, i % 8, i // 8))
print("imax", out)

s = 0
for i in range(10):
    s += i % -3 + i // -3
print("negdiv", s)

d = 3
s = 0
for i in range(10):
    s += i % d + i // d
print("vardiv", s)

s = 0
for i in range(3):
    for i in range(4):
        s += i % 3
    s += i % 3
print("nested", s)

s = 0
for a in range(3):
    for b in range(a, a + 4):
        s += b % 3 + b // 3
print("compose", s)

s = 0
for i in range(20):
    s += (i & 7) % 3 + (i >> 1) % 3 + (i % 5) % 3
print("prop", s)

xs = [1, 2, 3, 4, 5]
s = 0
for k in range(len(xs)):
    s += k % 3 + xs[k]
print("len", s)

def gen():
    t = 0
    for i in range(30):
        t += i % 7
    yield t
print("gen", next(gen()))
# --- expect ---
# loop 13218
# negstart 70
# reassign -10
# step2 36
# while 9
# after 1 1
# imax [(0, 3, 3074457345618258601, 3, 1152921504606846975), (1, 4, 3074457345618258601, 4, 1152921504606846975), (2, 5, 3074457345618258601, 5, 1152921504606846975), (0, 6, 3074457345618258602, 6, 1152921504606846975)]
# negdiv -27
# vardiv 21
# nested 9
# compose 18
# prop 51
# len 19
# gen 85
