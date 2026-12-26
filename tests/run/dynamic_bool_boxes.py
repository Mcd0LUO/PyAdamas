# Dynamic bool boxes from while loops match bool/int semantics in printing, list[object], membership tests and dict keys.
def no() -> object:
    return next(iter([False]), None)
def yes() -> object:
    return next(iter([True]), None)
f = no()
t = yes()
print("print", f, t, repr(f), repr(t))
print("hash", hash(f) == hash(0), hash(t) == hash(1))
xs: list[object] = [f, t]
print("list", xs, f in xs, t in xs, False in xs, True in xs, 0 in xs, 1 in xs)
d: dict[object, str] = {}
d[f] = "false"
d[0] = "zero"
d[t] = "true"
d[1] = "one"
print("dict", len(d), d, d[f], d[0], d[t], d[1])
bs: list[bool] = [False, True]
print("typed", f in bs, t in bs)

# --- expect ---
# print False True False True
# hash True True
# list [False, True] True True True True True True
# dict 2 {False: 'zero', True: 'one'} zero zero one one
# typed True True
