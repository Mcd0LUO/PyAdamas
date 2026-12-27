# Membership/count/index equality for mixed numeric containers (audit 149 boxed/mix regression).
#
# Containers with unknown elements carry no per-element tag: float is a CPYFLOAT box, two boxings of the same
# literal may get different addresses due to cache slot collisions. Membership/count/index must compare numerically (int exact,
# int/float mixed comparison promotes to double, same as pa_any_cmp), never by box address;
# the same object (including the same float box, e.g. NaN) still takes the shortcut path.
#
# Comparison: python3 tests/run/list_mixed_numeric_eq.py matches byte-for-byte.

xs = [1.0, "x", 2.5, 2.5]
print(xs[2] == xs[3], xs.count(xs[2]), xs.index(xs[3]))
print(2.5 in xs, xs.count(2.5), 1 in xs)

ys = [1.0, "x"]
print(ys[0] == 1, 1 in ys, ys.count(1))
print(ys[0] == 1.0, 1.0 in ys, ys.count(1.0))

# Same float box (NaN != NaN) still hits by object identity.
nan = float("nan")
zs = [nan, "x"]
print(nan in zs, zs.count(nan), zs.index(nan))

# --- expect ---
# True 2 2
# True 2 True
# True True 1
# True True 1
# True 1 0
