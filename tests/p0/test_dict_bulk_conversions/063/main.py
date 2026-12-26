
a: dict[str, int] = {"x": 3, "y": -2}
d: dict[str, float] = {"x": 0.5}
d.update(a)
print(d["x"], d["y"], a["x"])
e: dict[str, float] = {}
e |= a
print(e["x"], e["y"])
kw: dict[str, int] = {}
kw.update(**a)
print(len(kw), "x" in kw)
u: dict[str, float] = {**a}
v = u | a
print(u["x"], v["y"])
n: dict[int, int] = {4: -7}
m: dict[int, float] = {}
m.update(n)
print(m[4], n[4])
f: dict[str, object] = {}
f.update(**u, flag=True, score=2.25)
print(f["x"], f["flag"] is True, f["score"])
nil = {"n": None}
f.update(nil)
print(f["n"] is None)
d.update(a, x=42)
print(d["x"], a["x"])
try:
    d.update({"z": 10}, **a, x=99)
except TypeError:
    print("duplicate", "z" in d, d["x"])
d.update({})
d |= {}
d.update(d)
print(len(d))

# --- expect ---
# 3.0 -2.0 3
# 3.0 -2.0
# 2 True
# 3.0 -2.0
# -7.0 -7
# 3.0 True 2.25
# True
# 42.0 3
# duplicate False 42.0
# 2
