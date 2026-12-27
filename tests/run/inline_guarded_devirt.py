# Guarded devirtualization semantics pinning (PYADAMAS_INLINE_OPT): monomorphic/bimorphic call sites, inherited shared
# methods, non-leaf small methods with arguments (guarded direct call), exceptions crossing devirt call sites (EH fast path
# coverage), subclasses defined later flowing into base-statically-typed call sites (guards must fall back to the original vcall).
class Base:
    def __init__(self, x: int) -> None:
        self.x = x
    def get(self, i: int) -> int:
        return self.x + i
    def val(self) -> int:
        return self.x
    def boom(self) -> int:
        raise ValueError("boom")


class Sub(Base):
    def val(self) -> int:
        return self.x * 2


class Sub2(Base):
    pass


def use(b: Base, i: int) -> int:
    return b.get(i) + b.val()


total: int = 0
objs: list[Base] = [Base(3), Sub(5), Sub2(7)]
for r in range(2000):
    for o in objs:
        total += use(o, r % 5)
print(total)

caught: int = 0
for r in range(100):
    try:
        objs[r % 3].boom()
    except ValueError as e:
        caught += 1
print(caught)


class Late(Base):
    def val(self) -> int:
        return self.x + 100


def use2(b: Base) -> int:
    return b.val()


late: Late = Late(1)
base: Base = Base(1)
print(use2(late))
print(use2(base))
print(use2(Sub(2)))

class Acc:
    def __init__(self, x: int) -> None:
        self.x = x
    def m(self) -> int:
        return self.x + helper(self.x)


def helper(x: int) -> int:
    return x * 2


acc: Acc = Acc(7)
gtotal: int = 0
for i in range(1000):
    gtotal += acc.m()
print(gtotal)


# --- expect ---
# 82000
# 100
# 101
# 1
# 4
# 21000
