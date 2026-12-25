from defs import Base, Child, put, fetch

b = Base(4)
o: object = b
print(o.x, o.rate == 1.5, o.flag, getattr(o, "x"), hasattr(o, "nope"))
setattr(o, "tag", 7)
print(o.tag, fetch(b, "tag"))
o.tag = 8
print(o.tag)
b2 = Base(1)
o2: object = b2
print(hasattr(o2, "tag"))
try:
    setattr(o, "readonly", 3)
except AttributeError:
    print("readonly")
o.doubled = 10
print(b.x, o.doubled)
c = Child(2)
co: object = c
setattr(co, "z", 11)
print(co.x, co.y, co.z)
k = "x"
print(getattr(o, k), fetch(b, "tag"))
put(o, "via", 14)
print(o.via)
setattr(o, "self_ref", b)
print(o.self_ref is b)

class SubOwner(Base):
    def __init__(self, v: int) -> None:
        super().__init__(v)
        self.extra = v + 2

so = SubOwner(5)
put(so, "via_sub", 12)
print(fetch(so, "via_sub"), fetch(so, "x"), fetch(so, "extra"))

class Entry:
    def __init__(self) -> None:
        self.a = 3
        self.rate = 2.5
        self.flag = True

e = Entry()
put(e, "b", 13)
print(fetch(e, "b"), fetch(e, "rate") == 2.5, fetch(e, "flag"))

# --- expect ---
# 4 True True 4 False
# 7 7
# 8
# False
# readonly
# 10 20
# 2 3 11
# 10 8
# 14
# True
# 12 5 7
# 13 True True
