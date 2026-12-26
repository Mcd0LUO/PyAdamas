# d.get(k) returns None when missing instead of raising KeyError
d = {"a": 1}
print(d.get("a"))
print(d.get("zz"))
print(d.get("zz", 42))
v = d.get("a")
assert v is not None   # T | None must be null-checked before use
print(v + 1)
w = d.get("zz")
print(w)
if w is not None:
    print("not none")
else:
    print("is none")

# Keeps original value when hit is int 0; only missing keys return the default None.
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
