# P5 wrap-up (dynattr): unknown receiver obj.m(...) after a static method-table miss dispatches
# 'get attribute -> call the callable value' (instance dict / __getattr__ / __getattribute__).
#
# Old implementation: pa_dyn_resolve_site raised AttributeError right after the name-table miss -- even if the
# instance dict held a bound method or __getattr__ would return a callable value.
# Now: a callable value in heap-closure form is called with an adapter generated for the site's argc (sites
# uniformly pass self; the adapter drops it then forwards to the bound closure); a non-callable value reports a
# clear TypeError (CPython also raises TypeError).
from typing import Any, Callable


class DictCaller:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def _mul(self, n: int) -> int:
        return self.base * n


d = DictCaller(3)
# Bound method in the instance dict (same heap-closure form across modules)
setattr(d, "mul", d._mul)
x: Any = d
print(x.mul(14))


class Hooked:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def _add(self, n: int) -> int:
        return self.base + n

    def __getattr__(self, name: str) -> Callable[[int], int]:
        return self._add


h = Hooked(10)
y: Any = h
print(y.plus(5))
z: Any = h
print(z.other(1))


class AnyHook:
    def __getattr__(self, name: str) -> Any:
        return self._twice

    def _twice(self, a: int, b: int) -> int:
        return (a + b) * 2


q: Any = AnyHook()
print(q.combine(1, 2))


class Zero:
    def __getattr__(self, name: str) -> Any:
        return self.relay

    def relay(self) -> int:
        return 7


w: Any = Zero()
print(w.go())


class Impl:
    def fixed(self) -> int:
        return 9


impl = Impl()


class ViaGetattribute:
    def __getattribute__(self, name: str) -> Any:
        return impl.fixed


g: Any = ViaGetattribute()
print(g.whatever())


class NotCallable:
    def __getattr__(self, name: str) -> int:
        return 1


n: Any = NotCallable()
try:
    n.boom()
except TypeError:
    print("not-callable")


# Non-callable value in the instance dict: likewise a clear TypeError, never calls the int as a code pointer.
setattr(d, "num", 5)
m: Any = d
try:
    m.num()
except TypeError:
    print("dict-not-callable")


class Mixed:
    def _mix(self, a: float) -> float:
        return a + 0.5

    def __getattr__(self, name: str) -> Callable[[float], float]:
        return self._mix


mx: Any = Mixed()
# int argument passed to a float parameter: the callee converts int->float (same contract as static dispatch)
print(mx.blend(2))
print(mx.blend(2.25))
# --- expect ---
# 42
# 15
# 11
# 6
# 7
# 9
# not-callable
# dict-not-callable
# 2.5
# 2.75
