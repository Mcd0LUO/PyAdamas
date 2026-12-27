# Module-level `s = s + t`: -O2 takes pa_str_iadd_slot (in-place append when sole owner).
# Output must be byte-identical with CPython; aliasing takes the slow path (reallocates when rc>1).

s = ""
for i in range(2000):
    s = s + "x"
print(len(s), s[-1])

t = "a"
u = "b"
for i in range(3):
    t = t + u
print(t)

# Aliasing: x and y point to the same string, so concatenating into x must not change y.
x = "hi"
y = x
x = x + "!"
print(x)
print(y)

# Interleaved with int to confirm no accidental change.
n = 0
acc = ""
for i in range(5):
    n = n + i
    acc = acc + str(i)
print(n, acc)

# --- expect ---
# 2000 x
# abbb
# hi!
# hi
# 10 01234
