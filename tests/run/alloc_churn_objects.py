# alloc_churn_objects.py -- allocation/free path churn (regular regression for allocator debug switches)
#
# Covers all runtime allocator object kinds and free paths: short/long str (SSO and heap strings),
# list (inline/growing), dict, tuple, class instances, closures, exceptions, generators, big literals
# and JSON boxes. The default runtime uses plain malloc/free; PYADAMAS_CANARY=1 /
# PYADAMAS_GUARD=1 runs the debug runtime from the same sources (tail canary / guard
# page); this case confirms that path has no false reports and object contents are correct.
import json


class Point:
    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y


def make_closure(n: int):
    def inner(k: int) -> int:
        return n + k
    return inner


def gen_sums(n: int):
    i = 0
    while i < n:
        yield i * 2
        i += 1


total = 0
for i in range(120):
    short = "s" * (i % 7)          # SSO short string
    long_s = "L" * (i % 40 + 8)    # Heap string (>7 bytes)
    xs = [i, i + 1, short]
    xs.append(long_s)              # Trigger capacity growth
    d = {"n": i, "xs": xs, "s": long_s}
    t = (i, short, long_s)
    p = Point(i, i * 2)
    f = make_closure(i)
    try:
        raise ValueError("boom")
    except ValueError:
        pass
    g = gen_sums(4)
    big = 10 ** 30 if i % 10 == 0 else 0
    j = json.parse('{"a": [1, true, null], "b": "x"}')
    total += p.x + p.y + f(3) + len(long_s) + len(t[2])
    for v in g:
        total += v
    total += len(json.stringify(j))
    if i % 40 == 0:
        print("churn", i, total, short == "s" * (i % 7), d["n"] == i, big > 0)

print("done", total)
print(json.stringify([1.5, 2.0]))
print(json.stringify({"ok": json.bool(True), "n": 3, "extra": json.null()}))

# --- expect ---
# churn 0 63 True True True
# churn 40 7423 True True True
# churn 80 21183 True True True
# done 40800
# [1.5, 2.0]
# {"ok": true, "n": 3, "extra": null}
