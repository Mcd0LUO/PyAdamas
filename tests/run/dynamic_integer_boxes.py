# Integer results from next(it, None) use a dedicated dynamic integer box and preserve int64 semantics
# through locals, parameters, returns, closures, containers, sets and JSON dynamic access.
# Dynamic-domain None/bool use canonical singleton boxes, distinct from integers 0/1 (including list[object]
# printing and JSON output); % formatting, type() and format() remain capability gaps (see
# historical dynamic-value audit notes).

def relay(value: object) -> object:
    return value

def ident(value: object) -> object:
    return value

it = iter([0, 1])
a = next(it, None)
b = next(it, None)
c = next(it, None)
print(a is None, b is None, c is None)
print(a, b, c, bool(a), bool(b), bool(c))
print(a == 0, a == False, a != 0, a < 1, a >= 0)
print(isinstance(a, int), isinstance(a, bool), isinstance(a, float), isinstance(a, str))
print(a + 9223372036854775807 + 1)
print(a + 1, a - 1, a * -1)
print(str(a), repr(a), f"{a}")

r = relay(a)
print(r is None, r + 9223372036854775807 + 1)
print(ident(a) is None, ident(None) is None)

def make(x: object):
    def read() -> object:
        return x
    def read_default(y: object = x) -> object:
        return y
    return read, read_default

f, fd = make(a)
print(f() is None, f() + 9223372036854775807 + 1)
print(fd() is None, fd() + 9223372036854775807 + 1)

xs: list[object] = [a, b, None]
print(xs, a in xs, 0 in xs, None in xs)
ys: list[object] = []
ys.append(a)
print(len(ys), ys[0] is None, ys[0])

d: dict[object, int] = {}
d[a] = 7
print(len(d), d[a], d[0], a in d, 0 in d)
s: set[object] = {a}
print(len(s), a in s, 0 in s)
print(sorted([a, 2, -1]))

di: dict[int, str] = {0: 'z'}
di[a] = 'new'
print(di, di[0])

flags = iter([False, True])
f0 = next(flags, None)
f1 = next(flags, None)
print(f0, isinstance(f0, bool), f0 == False, f0 + 9223372036854775807 + 1)
print(f1, isinstance(f1, bool), f1 + 9223372036854775807 + 1)

import json
print(json.stringify(a), json.type(a), json.as_int(a))
print(json.stringify({'k': a}), json.stringify([a, None]))
print(json.get(json.parse('[10,20]'), a), json.has(json.parse('[10,20]'), a))
# json.len returns 1 for numbers; make the dynamic integer box use the same fallback.
print(json.len(a))

# --- expect ---
# False False True
# 0 1 None False True False
# True True False True True
# True False False False
# -9223372036854775808
# 1 -1 0
# 0 0 0
# False -9223372036854775808
# False True
# False -9223372036854775808
# False -9223372036854775808
# [0, 1, None] True True True
# 1 False 0
# 1 7 7 True True
# 1 True True
# [-1, 0, 2]
# {0: 'new'} new
# False True True -9223372036854775808
# True True -9223372036854775807
# 0 int 0
# {"k": 0} [0, null]
# 10 True
# 1
