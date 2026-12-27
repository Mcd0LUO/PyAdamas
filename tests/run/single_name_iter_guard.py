# 448: enumerate / zip with a **single name** as target also need an iteration guard.
# The fast path required a destructurable target (`for i, v in ...`); single-name targets fell to the materialized path
# and never saw length changes of the source container -- mutating a dict during iteration silently finished.
# Single-name targets now take the fast path: bind_iter_pair builds the pair tuple and assigns it.


d: dict[str, int] = {"a": 1, "b": 2}
e: dict[str, int] = {"x": 3, "y": 4}
for pair in zip(d, e):
    print(pair[0], pair[1])

for kv in enumerate([10, 20]):
    print(kv[0], kv[1])

s: set[int] = set([1, 2])
try:
    for kv in enumerate(s):
        s.add(9)
except RuntimeError as err2:
    print("RE2", err2)

f: dict[str, int] = {"a": 1}
g: dict[str, int] = {"x": 2}
try:
    for pair in zip(f, g):
        f["n" + pair[0]] = 1
except RuntimeError as err:
    print("RE", err)
# --- expect ---
# a x
# b y
# 0 10
# 1 20
# RE2 Set changed size during iteration
# RE dictionary changed size during iteration
