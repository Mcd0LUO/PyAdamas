# In the dynamic domain (object/unknown), None/False/True use canonical singleton boxes; integers (including 0/1)
# stay raw machine words; covers identity, equality, truthiness, container keys/membership, JSON, type introspection,
# typed send/receive, closure defaults and generator yield.

def show(x: object):
    print(x is None, x is False, x is True, x == 0, bool(x),
          isinstance(x, int), isinstance(x, bool), str(x), repr(x))

show(None)
show(False)
show(True)
show(0)
show(1)
show(0.0)
show("")
show(2.5)

print(0 == None, False == None, 0 == False, 0.0 == None, False is 0, True is 1)
print(None is None, False is False, True is True, None is False)

def truth(x: object) -> bool:
    return bool(x)

print(truth(None), truth(False), truth(True), truth(0), truth(1), truth(0.0), truth(""))

xs: list[object] = [None, False, True, 0, 1, 0.0, 2.5, ""]
print(len(xs), xs)
print(xs[0] is None, xs[1] is False, xs[2] is True,
      xs[3] == 0, xs[3] is False, None in xs, 0 in xs, False in xs)

t: tuple[object, object, object] = (None, False, 0)
print(t[0] is None, t[1] is False, t[2] == 0, t[2] is False)

d: dict[object, int] = {}
d[None] = 1
d[False] = 2
d[0] = 3
d[1] = 4
d[True] = 5
d[0.0] = 6
print(len(d), d)
print(d[None], d[False], d[0], d[True], d[1])

s: set[object] = set()
s.add(None)
s.add(False)
s.add(0)
s.add(True)
s.add(1)
s.add(0.0)
print(len(s), None in s, False in s, 0 in s, 2 in s)

g: dict[str, object] = {"z": 0}
print(g.get("z") is None, g.get("missing") is None, g.get("z"), g.get("missing"))

import json
for txt in ("null", "false", "true", "0", "1"):
    v = json.parse(txt)
    print(txt, v is None, v is False, v is True, v == 0, bool(v),
          isinstance(v, int), isinstance(v, bool), json.stringify(v), str(v), repr(v))

def to_int(x: object) -> int:
    return x

def to_bool(x: object) -> bool:
    return x

a = next(iter([0]), None)
b = next(iter([False]), None)
print(to_int(a), to_bool(a), to_bool(b))
xs_i: list[int] = [99]
xs_i[0] = a
print(xs_i)

def make(x: object):
    def cap() -> object:
        return x
    def dflt(y: object = x) -> object:
        return y
    return cap, dflt

r, dd = make(0)
print(r() is None, r(), dd() is None, dd())

def vals():
    yield None
    yield False
    yield True
    yield 0
    yield 1

ys: list[object] = []
for y in vals():
    ys.append(y)
print(ys)
print(ys[0] is None, ys[1] is False, ys[2] is True, ys[3] == 0, ys[3] is False)

# --- expect ---
# True False False False False False False None None
# False True False True False True True False False
# False False True False True True True True True
# False False False True False True False 0 0
# False False False False True True False 1 1
# False False False True False False False 0.0 0.0
# False False False False False False False  ''
# False False False False True False False 2.5 2.5
# False False True False False False
# True True True False
# False False True False True False False
# 8 [None, False, True, 0, 1, 0.0, 2.5, '']
# True True True True False True True True
# True True True False
# 3 {None: 1, False: 6, 1: 5}
# 1 6 6 5 5
# 3 True True True False
# False True 0 None
# null True False False False False False False null None None
# false False True False True False True True false False False
# true False False True False True True True true True True
# 0 False False False True False True False 0 0 0
# 1 False False False False True True False 1 1 1
# 0 False False
# [0]
# False 0 False 0
# [None, False, True, 0, 1]
# True True True True False
