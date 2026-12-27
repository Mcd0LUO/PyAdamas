# Membership/count/index equality for heterogeneous list literals: NaN identity shortcut + numeric comparison (P0-3,
# historical design notes §4.3）。
#
# History: `nan = float('nan'); zs = [nan, 'x']` was inferred as list[float] by the selfhost frontend,
# so membership/count/index used float value comparison (NaN != NaN) -> False/0/ValueError. C++ inferred heterogeneous
# literals as list[unknown]; the same float box takes the object-identity shortcut and the rest compare numerically.
#
# Covers: NaN identity hit (in/count/index), mixed numeric containers, int/float cross-type comparison,
# NaN == itself is False, missing elements still raise ValueError. Output matches CPython 3.14 byte-for-byte.

nan = float('nan')
zs = [nan, 'x']
print(nan in zs, zs.count(nan), zs.index(nan))

xs = [1.0, 'x', 2.5, 2.5]
print(xs[2] == xs[3], xs.count(xs[2]), xs.index(xs[3]))
print(2.5 in xs, xs.count(2.5), 1 in xs)

ys = [1.0, 'x']
print(ys[0] == 1, 1 in ys, ys.count(1))
print(ys[0] == 1.0, 1.0 in ys, ys.count(1.0))

print(nan == nan)
try:
    zs.index('missing')
except ValueError:
    print('ValueError')

# --- expect ---
# True 1 0
# True 2 2
# True 2 True
# True True 1
# True True 1
# False
# ValueError
