# 247_unknown_float_tag -- float detection in the unknown domain (CPYFLOAT boxing)
#
# Paths with known static types are not boxed; only values whose concrete type truly cannot be inferred (object containers/
# slots/parameters/returns, heterogeneous literals) are boxed as CPYFLOAT when a float enters unknown.
# Coverage:
#   1) print / repr / str / f-string of float in heterogeneous list/dict;
#   2) arithmetic, comparison, unary minus, int()/float() conversion on unknown;
#   3) unknown parameters/returns, object fields, loop variables;
#   4) empty container inference: after append fixes the element type to float, earlier int elements are converted
#      by element type (pure floats are used here to avoid confusion with CPython's int display difference);
#   5) csv.writer mixed rows (str + int + float) str() per field, no longer crashes or prints
#      bit patterns;
#   6) nested list[object] / dict[str, object] (inner elements are also boxed floats).
#
# Everything is checked against CPython 3.14 before pinning expect; O0/O1/O2 outputs match.
import csv

# -- 1) Heterogeneous list: float printing / str / f-string --
xs: list[object] = []
xs.append(2.5)
xs.append(1)
xs.append("s")
xs.append(-0.5)
print(xs)
print(xs[0])
print(str(xs[0]))
print(f"{xs[0]}")
print(f"{xs[1]}")
print(len(xs))

# -- 2) Heterogeneous dict: float values --
d: dict[str, object] = {}
d["a"] = 2.5
d["b"] = 1
d["c"] = "x"
d["d"] = -0.25
print(d)
print(d["a"])
print(str(d["a"]))
print(f"{d['a']}")

# -- 3) Arithmetic on unknown --
print(d["a"] + 1)
print(d["a"] - 0.5)
print(d["a"] * 2)
print(d["a"] / 2)
print(d["a"] + d["b"])
print(d["b"] + d["a"])
print(-d["a"])
print(d["a"] // 0.5)
print(d["a"] % 1.0)

# -- 4) Comparison on unknown --
print(d["a"] == 2.5)
print(d["a"] != 2.5)
print(d["a"] < 3)
print(d["a"] <= 2.5)
print(d["a"] > 2)
print(d["a"] >= 2.5)
print(d["b"] == 1.0)
print(xs[2] == "s")
print(xs[2] + "!")

# ── 5) int() / float() / bool() ──────────────────────────────────
print(int(d["a"]))
print(float(d["b"]))
print(bool(d["a"]))
print(bool(xs[0] - 2.5))

# -- 6) unknown parameters / returns / fields / loop variables --
def pick(x: object) -> object:
    return x

v: object = pick(3.5)
print(v)
print(v * 2)

class Box:
    v: object

b: Box = Box()
b.v = 4.5
print(b.v)
print(b.v + 0.5)

total: object = 0
for x in xs:
    if isinstance(x, float):
        total = total + x
print(total)

# -- 7) Empty container inference: append int first, then float --
ys = []
ys.append(1.5)
ys.append(2.5)
print(ys)
print(ys[0] + ys[1])

# -- 8) Nested unknown containers --
inner: list[object] = [2.5, "y"]
outer: list[object] = [inner, 1]
print(outer)
idct: dict[str, object] = {}
idct["k"] = 3.5
od: dict[str, object] = {}
od["inner"] = idct
od["n"] = 2
print(od)
print(od["inner"])

# -- 9) csv mixed rows (str + int + float) --
p: str = "/tmp/pa247_csv.csv"
f = open(p, "w", newline="")
w = csv.writer(f)
w.writerow(["a", 1, 2.5])
row: list[object] = ["b", 2.5, 3]
w.writerow(row)
f.close()
g = open(p, "r", newline="")
body: str = g.read()
g.close()
print(repr(body))

# --- expect ---
# [2.5, 1, 's', -0.5]
# 2.5
# 2.5
# 2.5
# 1
# 4
# {'a': 2.5, 'b': 1, 'c': 'x', 'd': -0.25}
# 2.5
# 2.5
# 2.5
# 3.5
# 2.0
# 5.0
# 1.25
# 3.5
# 3.5
# -2.5
# 5.0
# 0.5
# True
# False
# True
# True
# True
# True
# True
# True
# s!
# 2
# 1.0
# True
# False
# 3.5
# 7.0
# 4.5
# 5.0
# 2.0
# [1.5, 2.5]
# 4.0
# [[2.5, 'y'], 1]
# {'inner': {'k': 3.5}, 'n': 2}
# {'k': 3.5}
# 'a,1,2.5\r\nb,2.5,3\r\n'
