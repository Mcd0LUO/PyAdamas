# Three narrowing false-positive classes (0.499's T | None narrowing): walrus targets, isinstance branches,
# module-level 'define then initialize'. graphlib.py / pyclbr.py in the 628-file corpus were rejected because of these.


class Base:
    def name(self) -> str:
        return "base"


class Sub(Base):
    def extra(self) -> int:
        return 7


def walrus(d: dict[str, int]) -> int:
    # walrus participates in is not None: the assigned name n must narrow too.
    if (n := d.get("k")) is not None:
        return n + 1
    return 0


def early(d: dict[str, int]) -> int:
    # walrus + early return: m after the if is not None.
    if (m := d.get("k")) is None:
        return -1
    return m + 2


def isinst(x: Base | Sub) -> str:
    # isinstance true branch narrows to Sub, else branch keeps Base.
    if isinstance(x, Sub):
        return x.name() + str(x.extra())
    return x.name()


def opt(x: Base | None) -> str:
    if isinstance(x, Sub):
        return "sub"
    if x is None:
        return "none"
    return x.name()


print(walrus({"k": 1}), walrus({}))
print(early({"k": 1}), early({}))
print(isinst(Sub()), isinst(Base()))
print(opt(Sub()), opt(Base()), opt(None))

# --- expect ---
# 2 0
# 3 -1
# base7 base
# sub base none
