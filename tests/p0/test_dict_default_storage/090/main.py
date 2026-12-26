
d: dict[str, int] = {"x": 0}
print(d.get("z", "none"), d.get("x", "none"))
print(d.pop("z", "missing"), d.pop("x", "missing"))
a: dict[str, float] = dict(x=3)
print(a["x"])
b: dict[int, float] = {x: x for x in range(3)}
print(b[2])
s: dict[str, str] = {"s": "value"}
print(s.get("z", 2.5), s.get("s", 2.5))
print(s.pop("z", False), s.pop("s", False))
f: dict[str, float] = {"a": 1.25}
print(f.pop("z", None), f.pop("a", None))
print(f.setdefault("x", 5), f.setdefault("x", 6))
print(f["x"])
ii: dict[str, int] = {"a": 5}
ff: dict[str, float] = dict(ii, b=7)
print(ff["a"], ff["b"], ii["a"])
dyn: dict[str, object] = dict(**f, one=True)
print(dyn["x"], dyn["one"] is True)
objs: dict[int, object] = {i: i + 0.25 for i in range(3)}
print(objs[1])

# --- expect ---
# none 0
# missing 0
# 3.0
# 2.0
# 2.5 value
# False value
# None 1.25
# 5.0 5.0
# 5.0
# 5.0 7.0 5
# 5.0 True
# 1.25
