# Comparing two ints in unknown domain must be exact (precision audit).
#
# Background: pa_any_cmp / pa_any_cmp_t (tagged and desc/untagged entries) used to promote all
# numbers to double before comparing, losing low bits above 2^53: 9007199254740992 and
# 9007199254740993 compared equal (`==` True, `<` False). Fix: when both sides
# are int compare exactly as int64; mixed int/float still follows docs/reference/language.md comparison
# "promote then compare" (to double), so 9007199254740993 == 9007199254740992.0 is still True.
#
# Covers: heterogeneous list[unknown] subscript read, Any param (cross-function call), arithmetic results into
# unknown -- three producers; includes negative and int64 boundaries; mixed float semantics regression.
from typing import Any


def cmp_any(a: Any, b: Any) -> None:
    print(a == b, a < b, a != b, a > b, a <= b, a >= b)


# 1) audit original example: heterogeneous container subscript read (tagged path both sides PA_TAG_INT)
xs = [9007199254740992, 9007199254740993, "x"]
print(xs[0] == xs[1], xs[0] < xs[1], xs[0] != xs[1])
print(xs[1] > xs[0], xs[1] <= xs[0], xs[0] >= xs[1])

# 2) cross-function Any param (unknown decode via tag and probe entries, results must match)
cmp_any(xs[0], xs[1])
cmp_any(xs[1], xs[0])
cmp_any(xs[0], xs[0])

# 3) negative and int64 boundaries: double conversion also collapses adjacent integers
neg = [-9007199254740993, -9007199254740992, "x"]
print(neg[0] < neg[1], neg[0] == neg[1], neg[0] > neg[1])
top = [9223372036854775807, 9223372036854775806, "x"]
print(top[0] > top[1], top[0] == top[1])
low = [-9223372036854775807, -9223372036854775806, "x"]
print(low[0] < low[1], low[0] == low[1])

# 4) arithmetic results into unknown: 2 ** 53 and 2 ** 53 + 1
comp = [2 ** 53, 2 ** 53 + 1, "x"]
print(comp[0] == comp[1], comp[0] < comp[1])
cmp_any(2 ** 53, 2 ** 53 + 1)

# 5) mixed float semantics keep "promote then compare": int/float still convert to double, no exact mixed compare
f = [1, 1.0, 2.5, 9007199254740992.0, "x"]
print(f[0] == f[1], f[0] < f[1], f[0] != f[1])
print(f[2] == 2.5, f[2] < 3, 3 > f[2])
print(f[0] < f[2], f[2] > f[1], f[2] <= f[1])

# 6) bool in unknown arithmetic domain is just 0/1 (ANY_INT), unchanged by new branch
b = [True, 1, 0, "x"]
print(b[0] == b[1], b[0] > b[2], b[1] != b[2])

# --- expect ---
# False True True
# True False False
# False True True False True False
# False False True True False True
# True False False False True True
# True False False
# True False
# True False
# False True
# False True True False True False
# True False False
# True True True
# True True False
# True True True
