
d: dict[str, object] = {"a": 1.5, "b": -2.25}
v: object = d["a"]
print(v, v == 1.5, d["b"] == -2.25)
d["a"] = -0.5
print(d["a"], v)
def local() -> None:
    x: dict[int, object] = {1: 3.125, 2: -5.5}
    print(x[1], x[2], x[1] + x[2])
    y: dict[str, object] = {"f": 1.5, "i": 7, "s": "ok"}
    print(y["f"], y["i"], y["s"])
    z: dict[str, float] = {"a": 1.5}
    print(z["a"])
    separate: dict[str, object] = {}
    separate["x"] = 9.25
    print(separate["x"])
local()

# --- expect ---
# 1.5 True True
# -0.5 1.5
# 3.125 -5.5 -2.375
# 1.5 7 ok
# 1.5
# 9.25
