# Custom method decorators: the decorator chain is applied at class creation (bottom-up), instance calls go through
# the wrapper function in the class attribute; inheritance reads the same class attribute along the MRO.
# Class-receiver calls (C.m(obj, ...)) and super() targets can also be decorated methods.
def traced(f):
    def wrapper(self, a: int, b: int) -> int:
        print("call", a, b)
        return f(self, a, b) + 100
    return wrapper


def bump(f):
    def wrapper(self, x: int) -> int:
        return f(self, x) + 1
    return wrapper


def double(f):
    def wrapper(self, x: int) -> int:
        return f(self, x) * 2
    return wrapper


class Calc:
    base: int = 10

    def __init__(self, v: int) -> None:
        self.v = v

    @traced
    def add(self, a: int, b: int) -> int:
        return a + b + self.v

    def plain(self, x: int) -> int:
        return x * 2


class Chain:
    @bump
    @double
    def val(self, x: int) -> int:
        return x


class Sub(Calc):
    pass


c = Calc(5)
print(c.add(1, 2))
print(c.plain(4))

ch = Chain()
print(ch.val(3))

s = Sub(7)
print(s.add(2, 3))

# Class receiver: self passed explicitly; inherited decorated methods can also be called on the subclass class.
print(Calc.add(c, 4, 5))
print(Sub.add(s, 1, 1))


class Base:
    @bump
    def val(self, x: int) -> int:
        return x * 3


class Kid(Base):
    def call(self, x: int) -> int:
        return super().val(x) + 1000


k = Kid()
print(k.call(2))

# --- expect ---
# call 1 2
# 108
# 8
# 7
# call 2 3
# 112
# call 4 5
# 114
# call 1 1
# 109
# 1007
