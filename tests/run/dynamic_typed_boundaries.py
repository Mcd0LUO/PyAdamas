# Dynamic values written into typed slots, typed container membership queries and dict methods unbox according to the target type.
def zero() -> object:
    return next(iter([0]), None)
def no() -> object:
    return next(iter([False]), None)
def one() -> object:
    return next(iter([1]), None)

z = zero()
f = no()
o = one()

def local(x: object) -> int:
    y: int = x
    return y
print("local", local(z), local(o))

class Box:
    n: int = 7
b = Box()
b.n = z
print("field", b.n)
b.n = o
print("field2", b.n)

g: int = 7
def setg(x: object) -> None:
    global g
    g = x
setg(z)
print("global", g)
setg(o)
print("global2", g)

xs: list[int] = [0, 1, 20, 30]
print("contains", z in xs, f in xs, o in xs, 0 in xs, 1 in xs, 20 in xs)
print("index", xs.index(z), xs.count(z), xs.index(o), xs.count(f))
ys: list[int] = [0, 1, 20, 30]
ys.remove(z)
print("remove", ys)

di: dict[int, str] = {0: "zero", 1: "one"}
print("get", di.get(z), di.get(f), di.get(o))
print("dictin", z in di, f in di, o in di)
di[f] = "F"
print("dictwrite", di)
dd: dict[int, str] = {}
print("setdefault", dd.setdefault(z, "zero"), dd.setdefault(f, "F"))
print("dd", len(dd), dd)
print("pop", dd.pop(o, "absent"))

def inferred_rebind(x: object) -> object:
    n = 0
    n = x
    return n
print("inferred", inferred_rebind(next(iter(["str"]), None)))


def make_writer(x: object):
    n: int = 0
    def setn() -> int:
        nonlocal n
        n = x
        return n
    return setn
w = make_writer(next(iter([1]), None))
print("closure", w())

def make_inferred(x: object) -> object:
    n = 0
    def setn() -> None:
        nonlocal n
        n = x
    setn()
    return n
print("closure-inferred", make_inferred(next(iter(["str"]), None)))

# --- expect ---
# local 0 1
# field 0
# field2 1
# global 0
# global2 1
# contains True True True True True True
# index 0 1 1 1
# remove [1, 20, 30]
# get zero zero one
# dictin True True True
# dictwrite {0: 'F', 1: 'one'}
# setdefault zero zero
# dd 1 {0: 'zero'}
# pop absent
# inferred str
# closure 1
# closure-inferred str
