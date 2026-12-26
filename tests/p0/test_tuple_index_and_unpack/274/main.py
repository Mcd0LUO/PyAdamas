
t: tuple[int, float, bool, str] = (7, 1.5, False, "ok")
for i in range(4):
    print(t[i])
print(t[-3])
x, y = 8, 9
try:
    xs: list[int] = [1, 2, 3]
    x, y = xs
except ValueError:
    print("arity", x, y)
try:
    short: list[int] = [1]
    x, y = short
except ValueError:
    print("short", x, y)
def unpack(seq: object) -> None:
    a, b = seq
    print(a, b)
unpack([2.5, 3.5])
nested: tuple[list[int], str] = ([1, 2], "n")
wide: tuple[list[float], str] = nested
print(wide[0][1], nested[0][1])
try:
    print(t[-5])
except IndexError:
    print("bounds")

# --- expect ---
# 7
# 1.5
# False
# ok
# 1.5
# arity 8 9
# short 8 9
# 2.5 3.5
# 2.0 2
# bounds
