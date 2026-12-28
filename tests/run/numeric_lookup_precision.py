i = 9007199254740993
f = 9007199254740992.0
d = {f: 1, 1.0: 2}
s = {f, 1.0}
c = {i: 1, 1: 2}
t = {i, 1}
print(i in d, i in s, 1.5 in c, 1.5 in t, 1 in d, 1.0 in c)
print(d.get(i), c.get(1.5, 99), d.get(1), c.get(1.0))
try:
    print(c[1.5])
except KeyError:
    print("missing")
print({1} == {1.0}, {i} == {f}, {i} <= {f}, {f} >= {i})
print({1: 1} == {1.0: 1}, {1: 1} == {1: 1.0})
print(d.get(i, 42), c.get(1.0, 42))
words = {f: "rounded", 1.0: "one"}
print(words.get(i), words.get(1), words.get(i, "miss"))
print({i: 0} == {f: 0}, {0: i} == {0: f})
print(float("nan") in c, float("inf") in t, -0.0 in {0})


def check(x: object, y: object) -> None:
    print(x in [9007199254740992.0], y in [1])
    print(x in {9007199254740992.0}, y in {1})
    print([9007199254740992.0].count(x), [1].count(y))
    print(x in (9007199254740992.0, 0.0), y in (1, 2))


check(9007199254740993, 1.5)
check(9007199254740992, 1.0)

a: list[object] = [9007199254740992, 1]
b = [9007199254740992.0, 1.0]
print(a == b, b == a)
different: list[object] = [9007199254740993, 1]
print(different == b, b == different)


def erased(v: object) -> None:
    print(1 in v, 1.0 in v, 1.5 in v, 9007199254740993 in v)


erased({1.0, 9007199254740992.0})
erased({1, 9007199254740992})
erased([1.0, 9007199254740992.0])
erased([1, 9007199254740992])

# --- expect ---
# False False False False True True
# None 99 2 2
# missing
# True False False False
# True True
# 42 2
# None one miss
# False False
# False False True
# False False
# False False
# 0 0
# False False
# True True
# True True
# 1 1
# True True
# True True
# False False
# True True False False
# True True False False
# True True False False
# True True False False
