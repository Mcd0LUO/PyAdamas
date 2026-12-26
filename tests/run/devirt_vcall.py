# pyadamas: vdevirt
# Virtual call devirtualization (PYADAMAS_DEVIRT_VCALL, off by default) semantics: in the entry module with no imports,
# if all non-empty implementations of a vtable slot point to the same function -> VCall becomes direct call; different implementations must
# keep virtual dispatch (wrong direct call bypasses overrides and reads base values). Output matches CPython byte-for-byte.
#
# Both rules pinned: A "slot globally unique" (P5) and B "unique within static receiver class subclass closure" (P7).
# Key to B: an unrelated class overriding the same slot must not invalidate this call site (A fails, B hits), while a **subclass**
# override must keep virtual dispatch; multiple-inheritance thunk slots (index differs from base impl) conservatively skipped.
#
# Slots covered (vtable slot numbers in -O1 IR are in comments):
#   1) area   -- base impl + two non-overriding subclasses share it (unique -> direct call);
#   2) scaled -- same, with an int argument (receiver + arg calling convention must not change);
#   3) tag    -- one subclass overrides (not unique -> must keep vcall, dispatch by runtime class);
#   4) value  -- @property getter, one subclass overrides (not unique -> keep vcall);
#   0) __init__ -- two class groups have different impls (not unique -> vcall in constructor wrapper kept).
#
# Every class has subclasses => none is final, lower will not emit call.direct directly at call sites;
# otherwise there would be no VCall in baseline and this pass would not be tested.


class Shape:
    def __init__(self, n: int) -> None:
        self.n = n

    def area(self) -> int:
        return self.n

    def scaled(self, k: int) -> int:
        return self.n * k

    def tag(self) -> int:
        return 1


class Square(Shape):
    def tag(self) -> int:
        return 2


class Circle(Shape):
    pass


def area_of(s: Shape) -> int:
    return s.area()


def scaled_of(s: Shape, k: int) -> int:
    return s.scaled(k)


def tag_of(s: Shape) -> int:
    return s.tag()


shapes: list[Shape] = [Shape(3), Square(4), Circle(5)]
total: int = 0
for i in range(5):
    for s in shapes:
        total += area_of(s) + scaled_of(s, 2) + tag_of(s)
print("loop", total)

print("area", area_of(Square(7)), area_of(Circle(9)), area_of(Shape(11)))
print("tag", tag_of(Square(7)), tag_of(Circle(9)), tag_of(Shape(11)))
print("scaled", scaled_of(Circle(6), 3))


class Box:
    def __init__(self, v: int) -> None:
        self.v = v

    @property
    def value(self) -> int:
        return self.v


class BoxFlat(Box):
    pass


class BoxDoubled(Box):
    @property
    def value(self) -> int:
        return self.v * 2


def read_value(b: Box) -> int:
    return b.value


print("prop", read_value(Box(4)), read_value(BoxFlat(5)), read_value(BoxDoubled(6)))


# -- Rule B (P7: static receiver class specialization) --
# The next two groups deliberately break "slot globally unique" (rule A): Other also
# overrides weight/kind slots in its own vtable (slots are globally assigned by method name). But weight_of/kind_of
# static receiver type is Ledger, and within closure {Ledger, SubLedger} impl is unique -> rule B hits.
# Reverse: Meter overrides weight, Ledger closure is no longer unique -> must keep virtual dispatch (otherwise
# weight_of(Meter(3)) would get base impl 3 instead of 30).


class Ledger:
    def __init__(self, n: int) -> None:
        self.n = n

    def weight(self) -> int:
        return self.n

    def kind(self) -> str:
        return "ledger"


class SubLedger(Ledger):
    pass


class Other:
    def weight(self) -> int:
        return -1

    def kind(self) -> str:
        return "other"


class Meter(Ledger):
    def weight(self) -> int:
        return self.n * 10


def weight_of(x: Ledger) -> int:
    return x.weight()


def kind_of(x: Ledger) -> str:
    return x.kind()


print("static", weight_of(Ledger(7)), weight_of(SubLedger(8)), kind_of(SubLedger(9)))
print("override", weight_of(Meter(3)), weight_of(SubLedger(4)))
print("other", Other().weight(), Other().kind())


# Multiple inheritance: BaseB's slot in Multi's vtable is an adjustor thunk (different index
# from BaseB's own impl) -> rule B conservatively skips (necessary, else self adjustment is lost); BaseA is a layout
# base, slot in Multi is still the same impl -> can direct-call.
class BaseA:
    def val(self) -> int:
        return 3


class BaseB:
    def val(self) -> int:
        return 4


class Multi(BaseA, BaseB):
    pass


def val_of_a(x: BaseA) -> int:
    return x.val()


def val_of_b(x: BaseB) -> int:
    return x.val()


print("mi", val_of_a(Multi()), val_of_b(Multi()), val_of_a(BaseA()))


# Mid-function static type (positive): PA.m and PB.m conflict globally (rule A fails), static receiver type
# is PB, closure {PB, PC} has unique impl (PC does not override) -> rule B hits.
class PA:
    def m(self) -> int:
        return 1


class PB(PA):
    def m(self) -> int:
        return 2


class PC(PB):
    pass


def call_pb(x: PB) -> int:
    return x.m()


print("mid", call_pb(PB()), call_pb(PC()))


# Mid-function static type (negative): NC overrides NB.m, closure {NB, NC} not unique -> must virtual dispatch.
class NA:
    def m(self) -> int:
        return 5


class NB(NA):
    def m(self) -> int:
        return 6


class NC(NB):
    def m(self) -> int:
        return 7


def call_nb(x: NB) -> int:
    return x.m()


print("mid2", call_nb(NB()), call_nb(NC()))

# Property accessors: CellSub does not override value, closure getter/setter unique; CellOther is
# unrelated class also overriding getter/setter slots, rule A fails, rule B still hits.
class Cell:
    def __init__(self, v: int) -> None:
        self.v = v

    @property
    def value(self) -> int:
        return self.v

    @value.setter
    def value(self, x: int) -> None:
        self.v = x


class CellSub(Cell):
    pass


class CellOther:
    @property
    def value(self) -> int:
        return -100


def bump(c: Cell, d: int) -> int:
    c.value = c.value + d
    return c.value


print("prop2", bump(Cell(4), 3), bump(CellSub(5), 6), CellOther().value)


# Bound methods / static methods / class methods are not VCall direct-call candidates; rule B must not break them.
class Op:
    def __init__(self, base: int) -> None:
        self.base = base

    def apply(self, x: int) -> int:
        return self.base + x

    @staticmethod
    def twice(x: int) -> int:
        return x * 2

    @classmethod
    def hundred(cls) -> int:
        return 100


op = Op(10)
bound = op.apply
print("bound", bound(5), Op.twice(3), op.twice(4), Op.hundred(), op.hundred())


# --- expect ---
# loop 200
# area 7 9 11
# tag 2 1 1
# scaled 18
# prop 4 5 12
# static 7 8 ledger
# override 30 4
# other -1 other
# mi 3 3 3
# mid 2 2
# mid2 6 7
# prop2 7 11 -100
# bound 15 6 8 100 100
