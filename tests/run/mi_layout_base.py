# Multiple-inheritance field prefix (0.504): layout base = the first base class with fields in MRO order.
# Its fields keep their original offsets in the subclass, so 'mixin first, stateful base second' works unchanged.
# Six shapes, output must match CPython byte-for-byte.


# 1) Single inheritance
class Solo:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def get(self) -> int:
        return self.x


print(Solo(7).get())


# 2) C(A, B): primary base has fields (old behavior)
class Base:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def label(self) -> str:
        return "[" + self.name + "]"


class Plain:
    def tag(self) -> str:
        return "tag"


class Derived(Base, Plain):
    def __init__(self, name: str) -> None:
        self.name = name


d: Derived = Derived("d1")
print(d.label(), d.tag(), d.name)


# 3) C(B, A) where B has **no fields**: layout base is A, A's methods read fields with their own layout correctly
class Mixin:
    def log(self) -> str:
        return "mixin"


class State:
    sock: int

    def __init__(self) -> None:
        self.sock = 9

    def bind(self) -> int:
        return self.sock


class Combo(Mixin, State):
    def __init__(self) -> None:
        self.sock = 11


c: Combo = Combo()
print(c.sock, c.bind(), c.log())


# 4) Pure mixin (no fields) in second place
class Logger:
    def twice(self) -> str:
        return "l" + "l"


class Service(Base, Logger):
    def describe(self) -> str:
        return "svc:" + self.name


sv: Service = Service("s")
print(sv.describe(), sv.twice(), sv.label())


# 5) Diamond: shared ancestor offsets unchanged
class Root:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value

    def read(self) -> int:
        return self.value


class Left(Root):
    def left(self) -> int:
        return self.read() + 1


class Right(Root):
    def right(self) -> int:
        return self.read() + 2


class Diamond(Left, Right):
    pass


dia: Diamond = Diamond(10)
print(dia.read(), dia.left(), dia.right(), dia.value)


# 6) super() chain
class Sub(Base, Mixin):
    def __init__(self, name: str) -> None:
        super().__init__(name.upper())

    def describe(self) -> str:
        return "sub:" + self.name


sb: Sub = Sub("abc")
print(sb.name, sb.label(), sb.describe())

# --- expect ---
# 7
# [d1] tag d1
# 11 11 mixin
# svc:s ll [s]
# 10 11 12 10
# ABC [ABC] sub:ABC
