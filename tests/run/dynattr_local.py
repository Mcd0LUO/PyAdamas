# P4 (dynattr): same-module (not cross-module) __getattr__ / __getattribute__ dispatch.
# Cross-module consistency is covered by tests/modules/xmod_getattr, xmod_getattribute;
# this case covers the classdef path that computes resolution slots for local classes.
class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def __getattr__(self, name: str) -> int:
        return 42


p = Proxy(7)
# Static field hit: __getattr__ does not participate
print(p.base)
# Missing attribute: runtime __getattr__ returns 42 (no longer the dynamic dict default 0)
print(p.nope)
print(p.nope + 5)


class All:
    def __init__(self) -> None:
        self.x: int = 1

    def __getattribute__(self, name: str) -> int:
        return 9


a = All()
# __getattribute__ overrides every read: the existing field x is intercepted too
print(a.x)
print(a.zzz)
print(a.zzz * 2)
# CPython: All's __getattribute__ returns 9, so a.x is not 1
# --- expect ---
# 7
# 42
# 47
# 9
# 9
# 18
