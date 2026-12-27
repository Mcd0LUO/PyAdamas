# float-valued dict get/subscript store/accumulate/overwrite/comprehension/copy (0.313 fix regression)
# Root cause: dict lookup returned an int64 machine word (the float bit pattern) in %rax,
# while codegen read %xmm0 per the float static type -- get returned the default for existing keys and subscript reads got
# xmm0 residue (the 'non-literal float read-back corruption' was a read-path bug; storage was bit-correct).
# This case pins read-back across the DictGet/DictGetOr/DictPop/DictPopLast family, compared O0/O1/O2.

# -- get: existing key / missing key / default value --
d: dict[str, float] = {}
d["x"] = 1.5
print(d["x"])
print(d.get("x", 0.0))
print(d.get("nope", 9.25))
print(d.get("x"))
print(d.get("nope"))
print(d.get("nope") is None)

# Non-literal default value
fallback = -2.5
print(d.get("x", fallback))
print(d.get("nope", fallback))
print(d.get("nope2", 3.0))

# -- Non-literal float stored by subscript then read back --
def store_read(x: float) -> float:
    t: dict[str, float] = {}
    t["k"] = x
    y = x * 2.0  # Change the float register residue: read-back must not be affected by later arithmetic
    return t["k"] + y

print(store_read(1.5))
print(store_read(-3.25))
print(store_read(0.0))

def store_read_var(k: str, x: float) -> float:
    t: dict[str, float] = {}
    t[k] = x
    if k in t:
        return t[k]
    return -1.0

print(store_read_var("q", 9.5))
print(store_read_var("r", 0.125))

# -- Accumulation loops (contains+get and get-with-default forms) --
def accumulate(lat: float, paths: list[str]) -> dict[str, float]:
    lat_sum: dict[str, float] = {}
    for path in paths:
        if path in lat_sum:
            lat_sum[path] = lat_sum[path] + lat
        else:
            lat_sum[path] = lat
    return lat_sum

r = accumulate(0.25, ["a", "b", "a", "a", "b"])
print(r["a"], r["b"])
print(r.get("a", -1.0), r.get("b", -1.0), r.get("zz", -1.0))

def accumulate_get(lat: float, paths: list[str]) -> dict[str, float]:
    acc: dict[str, float] = {}
    for path in paths:
        acc[path] = acc.get(path, 0.0) + lat
    return acc

g = accumulate_get(0.5, ["p", "q", "p", "p", "q", "r"])
print(g["p"], g["q"], g["r"])

# -- float value overwrite --
ow: dict[str, float] = {"a": 1.0}
ow["a"] = 2.5
print(ow["a"], ow.get("a", 0.0))
ow["a"] = ow["a"] * 2.0
print(ow["a"])
ow["a"] = -0.5
print(ow["a"], len(ow))

# -- Comprehension / copy --
comp: dict[str, float] = {k: len(k) * 0.5 for k in ["a", "bb", "ccc"]}
print(comp["a"], comp["bb"], comp["ccc"])
cp = comp.copy()
cp["a"] = 9.5
print(comp["a"], cp["a"], cp.get("bb", -1.0))
print(len(cp))

# ── pop / setdefault ──
pd: dict[str, float] = {"a": 2.5, "b": 7.5}
p = pd.pop("a")
print(p, len(pd))
q = pd.pop("b", -1.0)
print(q)
r2 = pd.pop("nope", -2.5)
print(r2, len(pd))
pd["c"] = 1.25
sd = pd.setdefault("c", 9.0)
print(sd)
sd2 = pd.setdefault("d", 3.5)
print(sd2, pd["d"], len(pd))

# -- values / items iteration --
it: dict[str, float] = {"a": 0.5, "b": 1.5, "c": 2.5}
total = 0.0
for v in it.values():
    total = total + v
print(total)
for k, v in it.items():
    print(k, v)

# -- Cross-function borrowed read --
def read_key(dd: dict[str, float], k: str) -> float:
    return dd.get(k, -9.5)

print(read_key(it, "b"), read_key(it, "zz"))

# ── defaultdict(float) ──
import collections
ddf = collections.defaultdict(float)
ddf["v"] += 1.5
ddf["v"] += 0.25
print(ddf["v"], ddf.get("v", -1.0), ddf.get("w", -1.0), len(ddf))

# -- float keys --
fk: dict[float, str] = {1.5: "a", 2.5: "b"}
print(fk[1.5], fk.get(2.5, "?"), fk.get(9.5, "?"))
fk[3.5] = "c"
print(fk[3.5], len(fk))
fk2: dict[float, float] = {}
fk2[0.5] = 1.25
print(fk2[0.5], fk2.get(0.5, 0.0), fk2.get(0.25, -1.0))

# -- set[float].pop (unordered: only pins membership and length) --
sf: set[float] = {1.5, 2.5, 3.5}
x = sf.pop()
print(x == 1.5 or x == 2.5 or x == 3.5, len(sf))

# -- int-valued dict control (must be unaffected) --
di: dict[str, int] = {}
di["x"] = 3
print(di["x"], di.get("x", 0), di.get("nope", 7))
di["x"] = di["x"] + 4
print(di["x"])

# -- Read-back after a large table triggers reindex --
big: dict[str, float] = {}
i = 0
while i < 40:
    big["k" + str(i)] = i * 0.25
    i = i + 1
s = 0.0
j = 0
while j < 40:
    s = s + big["k" + str(j)]
    j = j + 1
print(s, big.get("k39", -1.0), big.get("absent", -1.0))

# -- f-string formatting read-back --
print(f"{ow['a']:.2f} {d.get('x', 0.0):.1f}")
# --- expect ---
# 1.5
# 1.5
# 9.25
# 1.5
# None
# True
# 1.5
# -2.5
# 3.0
# 4.5
# -9.75
# 0.0
# 9.5
# 0.125
# 0.75 0.5
# 0.75 0.5 -1.0
# 1.5 1.0 0.5
# 2.5 2.5
# 5.0
# -0.5 1
# 0.5 1.0 1.5
# 0.5 9.5 1.0
# 3
# 2.5 1
# 7.5
# -2.5 0
# 1.25
# 3.5 3.5 2
# 4.5
# a 0.5
# b 1.5
# c 2.5
# 1.5 -9.5
# 1.75 1.75 -1.0 1
# a b ?
# c 3
# 1.25 1.25 -1.0
# True 2
# 3 3 7
# 7
# 195.0 9.75 -1.0
# -0.50 1.5
