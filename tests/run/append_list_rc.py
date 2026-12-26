# Regression test for RC/content correctness of append-built lists passed to functions.
#
# Background bug: a `{}` literal without a type context built a dict with key_kind=3
# (machine-word compare); for keys that are dynamically built str values (append-built
# list elements, function params, str read via list indexing) an equal new object
# could not find the key -> KeyError. Fix in runtime/rt_dict.c: unknown key kinds
# (3/9) detect heap strings at runtime and hash/compare by content; src/ir/ir.cpp
#
# Coverage: append-built list passed as param + indexed read/write; str/int/float elements; nested calls;
# in-function list mutation; list as source of dict keys; typed/untyped param comparison.


def sum_list(xs: list, n: int) -> int:
    i = 0
    s = 0
    while i < n:
        s = s + xs[i]
        i = i + 1
    return s


def bump_list(xs: list, n: int) -> None:
    # In-function indexed write back to list (pointer/length must be correct after growth).
    i = 0
    while i < n:
        xs[i] = xs[i] + 1
        i = i + 1


def sum_float(xs: list, n: int) -> float:
    i = 0
    s = 0.0
    while i < n:
        s = s + xs[i]
        i = i + 1
    return s


def count_keys(d: dict, keys: list, n: int) -> None:
    # Original bug shape: untyped dict + append-built list + str keys.
    i = 0
    while i < n:
        k = keys[i % 4]
        d[k] = d.get(k, 0) + 1
        i = i + 1


def lookup2(d: dict, k1: str, k2: str) -> int:
    # Nested calls + lookup with dynamically built equal str keys.
    return d[k1] + d[k2]


def append_inside(n: int) -> list:
    # Function appends to list and returns it; elements are dynamic str.
    xs = []
    i = 0
    while i < n:
        xs.append("v" + str(i))
        i = i + 1
    return xs


# 1) append-built int list, passed for sum + written back inside function
ints = []
for j in range(1000):
    ints.append(j)
print("int_sum", sum_list(ints, 1000))
bump_list(ints, 1000)
print("int_bumped", ints[0], ints[999], sum_list(ints, 1000))

# 2) append-built float list, passed for sum
floats = []
for j in range(100):
    floats.append(float(j) + 0.5)
print("float_sum", sum_float(floats, 100))

# 3) append-built str list as dict key source (original bug shape)
keys = []
for j in range(4):
    keys.append("k" + str(j))
d = {}
count_keys(d, keys, 1000)
print("str_keys", d["k0"], d["k1"], d["k2"], d["k3"])

# 4) Nested calls: dynamically built new str keys lookup the same table
print("lookup2", lookup2(d, "k" + str(2), "k" + str(3)))

# 5) List appended in function then returned: pass + indexed read + table lookup
xs = append_inside(1000)
seen = {}
i = 0
while i < 1000:
    k = xs[i]
    seen[k] = seen.get(k, 0) + 1
    i = i + 1
print("append_inside", len(xs), xs[0], xs[999], seen["v0"], seen["v999"])

# 6) Control: typed list[str] param (passed before the fix too, needs regression protection)
typed_keys = []
for j in range(4):
    typed_keys.append("t" + str(j))


def count_typed(d: dict, keys: list[str], n: int) -> None:
    i = 0
    while i < n:
        k = keys[i % 4]
        d[k] = d.get(k, 0) + 1
        i = i + 1


d2 = {}
count_typed(d2, typed_keys, 1000)
print("typed_keys", d2["t0"], d2["t1"], d2["t2"], d2["t3"])

# 7) Control: int-key dict (no heap strings involved, fix must not break it)
d3 = {}
ints2 = []
for j in range(4):
    ints2.append(j * 2)
i = 0
while i < 100:
    k = ints2[i % 4]
    d3[k] = d3.get(k, 0) + 1
    i = i + 1
print("int_keys", d3[0], d3[2], d3[4], d3[6])

# 8) List modified inside function is visible to caller (pass-by-reference semantics)

def push(xs: list, v: int) -> None:
    xs.append(v)


lst = [1, 2, 3]
push(lst, 4)
push(lst, 5)
print("push", len(lst), lst[3], lst[4])

# --- expect ---
# int_sum 499500
# int_bumped 1 1000 500500
# float_sum 5000.0
# str_keys 250 250 250 250
# lookup2 500
# append_inside 1000 v0 v999 1 1
# typed_keys 250 250 250 250
# int_keys 25 25 25 25
# push 5 4 5
