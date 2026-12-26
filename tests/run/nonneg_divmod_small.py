# Constant division/modulo of non-negative dividends (unsigned magic path) semantics pin:
# same family as 190_nonneg_divmod, historical design notes section 5 "prop 51 -> -13".
#
# Coverage: range counters (provably non-negative) with %3/%7/8, //3/7/8 accumulation; and/shr/mod
# combined propagation; negative start takes the signed path; negative divisor; variable divisor; INT64_MAX
# boundary. Output matches CPython 3.14 byte for byte.

IMAX = 9223372036854775807

s = 0
for i in range(200):
    s += i % 3 + i % 7 + i // 3 + i // 7 + i % 8 + i // 8
print("loop", s)

s = 0
for i in range(20):
    s += (i & 7) % 3 + (i >> 1) % 3 + (i % 5) % 3
print("prop", s)

s = 0
for i in range(-10, 10):
    s += i % 3 + i // 3 + i % 8 + i // 8
print("negstart", s)

s = 0
for i in range(10):
    s += i % -3 + i // -3
print("negdiv", s)

d = 3
s = 0
for i in range(10):
    s += i % d + i // d
print("vardiv", s)

print("imax", IMAX % 3, IMAX // 3, IMAX % 7, IMAX // 7)

# --- expect ---
# loop 13218
# prop 51
# negstart 70
# negdiv -27
# vardiv 21
# imax 1 3074457345618258602 0 1317624576693539401
