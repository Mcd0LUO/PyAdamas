# dynattr wrap-up: when builtin getattr()'s attribute name is a runtime value and hits a **method**,
# return a bound method value (CPython semantics) instead of the old AttributeError.
#
# Old behavior: the pa_dyn_get_attr_or/_need chain only handled instance dict / static fields /
# __getattr__; a method name found by find_entry was not returned -- getattr(obj, "m") raised
# AttributeError (while hasattr on the same attribute was True, contradictory).
# Now: at runtime, "method implementation + bound self" is built into a closure value; holding, passing,
# and calling it behave like ordinary function values (runtime reinserts self as arg 0).
from typing import Any, Callable


class Counter:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def add(self, n: int) -> int:
        return self.base + n

    def zero(self) -> int:
        return self.base

    def scale(self, x: float) -> float:
        return x * 1.5


c = Counter(10)
k_add = "add"
k_zero = "zero"
k_scale = "scale"
# Bound self: method values fetched from different instances of the same class bind their own receiver
f_add = getattr(c, k_add)
print(f_add(5))
print(f_add(-3))
d = Counter(100)
g_add = getattr(d, k_add)
print(g_add(5), f_add(5))
# Zero-arg method
f_zero = getattr(c, k_zero)
print(f_zero())
# float params/return: same boxing/unboxing as dynamic method calls
f_scale = getattr(c, k_scale)
print(f_scale(2.0))
# Form with a default: when the method hits, return the method value rather than the default
print(getattr(c, k_add, None)(1))
# hasattr and getattr agree
print(hasattr(c, k_add))
# Attribute read on unknown receiver goes through the same chain and also returns a bound method value
x: Any = c
h = x.add
print(h(2))
# Assigned to a statically typed Callable variable: call site passes args/returns values per the real ABI,
# and the runtime trampoline adapts based on which params are float (raw double <-> unknown-domain box).
add_ref: Callable[[int], int] = f_add
print(add_ref(4))
scale_ref: Callable[[float], float] = f_scale
print(scale_ref(2.0))
# --- expect ---
# 15
# 7
# 105 15
# 10
# 3.0
# 11
# True
# 12
# 14
# 3.0
