# d.get(k) 缺失时返回 None，不再抛 KeyError
d = {"a": 1}
print(d.get("a"))
print(d.get("zz"))
print(d.get("zz", 42))
v = d.get("a")
assert v is not None   # 0.498：T | None 使用前必须先判空
print(v + 1)
w = d.get("zz")
print(w)
if w is not None:
    print("not none")
else:
    print("is none")

# 命中整数 0 时保留原值；只有缺失键才返回默认值 None。
z = {"n": 0}
print(z.get("n"))

# --- expect ---
# 1
# None
# 42
# 2
# None
# is none
# 0
