# Instance dict takes priority over __getattr__ (CPython semantics).
#
# Previous gap: when a class also has a dynamic dict slot (setattr of non-literal/non-static-table names),
# reading a missing attribute always went to __getattr__, so a name present in dict was shadowed by dunder value.
# CPython lookup order is "instance dict -> class attr", only if both miss is __getattr__ called;
# checked case by case below. __getattribute__ overrides all reads with dunder priority, dict not involved.


class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def __getattr__(self, name: str) -> int:
        return 42


p = Proxy(7)
# static field hit: dunder not involved
print(p.base)
# missing attribute: not in dict -> __getattr__
print(p.nope)
setattr(p, "extra", 99)
# dict hit: takes priority over __getattr__
print(p.extra)
print(p.extra + 1)
# confirm again that a missing name still goes to __getattr__
print(p.nope)
# overwrite: dict holds latest value
setattr(p, "extra", 100)
print(p.extra)
print(getattr(p, "extra"))
print(hasattr(p, "extra"))


class All:
    def __init__(self) -> None:
        self.base: int = 1

    def __getattribute__(self, name: str) -> int:
        return 9

    def __getattr__(self, name: str) -> int:
        return 42


a = All()
setattr(a, "extra", 7)
# __getattribute__ overrides all reads: static fields and dict hits both return 9 (same as CPython)
print(a.base)
print(a.extra)
print(a.nope)
# --- expect ---
# 7
# 42
# 99
# 100
# 42
# 100
# 100
# True
# 9
# 9
# 9
