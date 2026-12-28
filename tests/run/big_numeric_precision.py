from __future__ import annotations


def compare(x: object, y: object) -> None:
    print(x == y, x < y, x > y, x in [y])
    d: dict[object, int] = {x: 1, y: 2}
    print(len(d), d[x], d[y])


a: big = 18446744073709551616
b: big = 18446744073709551617
c: big = 9007199254740992
compare(a, 18446744073709551616.0)
compare(b, 18446744073709551616.0)
compare(c, 9007199254740992.0)
compare(c, 9007199254740992)


def cmp(x: big, y: object) -> None:
    print(x == y, x > y, x < y, y < x)


cmp(b, 18446744073709551616.0)
one: big = 1
cmp(one, 1.5)

n: big = 18446744073709551616
v: list[big] = [one, n]
table = {one: 1, n: 2}
keys = {one, n}
print(1.5 in v, v.count(1.5), 1.5 in table, 1.5 in keys)
print(1.0 in v, 1.0 in table, 1.0 in keys)
print(18446744073709551616.0 in v, 18446744073709551616.0 in table)

# --- expect ---
# True False False True
# 1 2 2
# False False True False
# 2 1 2
# True False False True
# 1 2 2
# True False False True
# 1 2 2
# False True False True
# False False True False
# False 0 False False
# True True True
# True True
