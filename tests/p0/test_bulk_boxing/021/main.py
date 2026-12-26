
s: set[object] = set()
s.add(None)
print(None in s)
s.clear()
s.add(0)
print(None in s)
src: list[bool] = [False, True]
dst: list[object] = [None]
dst.extend(src)
print(dst, dst[1] is False, dst[2] is True)
d: dict[str, object] = {}
b: dict[str, bool] = {"a": False, "b": True}
d.update(b)
print(d["a"] is False, d["b"] is True)

# --- expect ---
# True
# False
# [None, False, True] True True
# True True
