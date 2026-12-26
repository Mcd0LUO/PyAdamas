# P5 (dynattr wrap-up): runtime attribute hooks for unknown static type receivers.
#
# After `x: Any = obj`, all reads go through pa_dyn_get_attr (runtime name lookup in MRO field table).
# Gap from P3: this path only queried fields, neither instance dict nor __getattr__,
# so dynamic attributes on Any variables had less semantics than on known-type variables.
from typing import Any


class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def __getattr__(self, name: str) -> int:
        return 42


p = Proxy(5)
x: Any = p
# Field: old path (MRO field table)
print(x.base)
# Missing attribute: runtime __getattr__ hook
print(x.nope)
print(x.nope + 5)
# Instance dict takes priority: after setattr on typed receiver, Any variable reads same instance
setattr(p, "extra", 99)
print(x.extra)
print(x.extra + 1)


class Plain:
    def __init__(self) -> None:
        self.v: int = 3


q = Plain()
setattr(q, "w", 4)
y: Any = q
print(y.v)
# Class without __getattr__: dict hit on Any variable must also work (old impl raised AttributeError)
print(y.w)
print(y.w + 1)


class All:
    def __getattribute__(self, name: str) -> int:
        return 9

    def __getattr__(self, name: str) -> int:
        return 42


a = All()
setattr(a, "extra", 7)
z: Any = a
# __getattribute__ overrides all reads: Any path follows it too (dict/getattr not involved)
print(z.anything)
print(z.extra)
# --- expect ---
# 5
# 42
# 47
# 99
# 100
# 3
# 4
# 5
# 9
# 9
