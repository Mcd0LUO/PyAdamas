# Multiple-inheritance field layout: non-primary base methods touching fields are rejected; below are all **allowed** shapes,
# output must match CPython byte-for-byte. The rejected case is in
# tests/strict/mi_non_primary_base_fields.py.


# 1) Single inheritance: unaffected
class Solo:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def get(self) -> int:
        return self.x


s: Solo = Solo(7)
print(s.get(), s.x)


# 2) Multiple inheritance, primary base (first) has fields: allowed (layout prefix unchanged)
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


# 4) Pure mixin: non-primary base has no fields and methods do not touch self.<field> -- must stay allowed
class Logger:
    def log(self, msg: str) -> str:
        return "log:" + msg

    def twice(self) -> str:
        return self.log("a") + self.log("b")


class Service(Base, Logger):  # state lives in the primary base; Logger is a pure mixin (no fields)
    def __init__(self, name: str) -> None:
        self.name = name


svc: Service = Service("svc")
print(svc.twice(), svc.label(), svc.name)


# 5) Diamond: shared ancestor offsets unchanged in subclasses -> allowed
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


# 6) super() chain: primary base prefix + extra mixin, cooperative calls match CPython
class Mixin:
    def describe(self) -> str:
        return "mixin"


class Sub(Base, Mixin):
    def __init__(self, name: str) -> None:
        super().__init__(name.upper())

    def describe(self) -> str:
        return "sub:" + self.name


sb: Sub = Sub("abc")
print(sb.name, sb.label(), sb.describe())

# --- expect ---
# 7 7
# [d1] tag d1
# log:alog:b [svc] svc
# 10 11 12 10
# ABC [ABC] sub:ABC
