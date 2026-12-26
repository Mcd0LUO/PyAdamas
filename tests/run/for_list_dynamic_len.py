# for-loop length cache regression: when elements are added/removed in the body, follow CPython's "re-read len each step" semantics
a = [1, 2]
for x in a:
    a.pop()
print("pop-all", a)

b = [1, 2, 3]
seen: list[int] = []
for x in b:
    seen.append(x)
    if len(b) < 6:
        b.append(x + 10)
print("append", seen, b)

c = [10, 20, 30, 40]
for x in c:
    if x == 20:
        del c[2]
print("del", c)

d = [1, 2, 3, 4]
for x in d:
    if x == 1:
        d[1:3] = []
print("slice", d)

# Side-effect-free loops still use the cached length (IndexLoadUnchecked path unaffected)
e = [5, 6, 7]
tot = 0
for x in e:
    tot += x
print("clean", tot)

# Tuples are immutable: the length patch does not apply, behavior unchanged
t = (1, 2, 3)
s = 0
for x in t:
    s += x
print("tuple", s)

# Strings are immutable
n = 0
for ch in "abc":
    n += 1
print("str", n)

# Also holds inside a function body (non-entry)
def shrink(xs: list[int]) -> int:
    k = 0
    for v in xs:
        xs.pop()
        k += 1
    return k

print("func", shrink([1, 2, 3, 4]))

# --- expect ---
# pop-all [1]
# append [1, 2, 3, 11, 12, 13] [1, 2, 3, 11, 12, 13]
# del [10, 20, 40]
# slice [1, 4]
# clean 18
# tuple 6
# str 3
# func 2
