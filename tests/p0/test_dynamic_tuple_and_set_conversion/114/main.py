
t = (1, 2.5, False, "hello", [4])
for x in t:
    print(x)
s: set[object] = set()
s.update({1.5, 2.5})
print(len(s), 1.5 in s)
def view() -> None:
    row = (3.25, True, None, [7])
    vals = [item for item in row]
    for item in row:
        print(item)
    print(vals[0], vals[1] is True, vals[2] is None, vals[3] is row[3])
view()
s.update((False, 3.75))
print(len(s), False in s, 3.75 in s)
dst: set[float] = {9.0}
raw: set[object] = {1.25, 2}
dst.update(raw)
print(1.25 in dst, 2.0 in dst)
bad: set[object] = {4.5, "bad"}
try:
    dst.update(bad)
except TypeError:
    print(len(dst), 4.5 in dst)
q = set((False, 1.75, "s"))
print(len(q), False in q, 1.75 in q, "s" in q)
def consume(t: tuple[int, ...]) -> None:
    z: set[float] = set()
    z.update(t)
    print(len(z), 4.0 in z)
consume((2, 3, 4))

# --- expect ---
# 1
# 2.5
# False
# hello
# [4]
# 2 True
# 3.25
# True
# None
# [7]
# 3.25 True True True
# 4 True True
# True True
# 3 False
# 3 True True True
# 3 True
