# P6 (2) (dynattr wrap-up): when unknown receiver obj.m(...) misses the name table and forwards to a callable
# from the instance dict / __getattr__, the runtime checks argument count against the target signature.
#
# Old behavior: arguments were stuffed positionally into the target closure -- missing arguments made the callee read wrong registers
# (garbage/crash), extra arguments were silently ignored; both silent wrong values. CPython raises TypeError
# for any argument count/signature mismatch ("xxx() missing 1 required positional argument"
# / "xxx() takes N positional arguments but M were given"）。
from typing import Any


def make_adder(init: int):
    def add2(a: int, b: int) -> int:
        return init + a + b
    return add2


class Box:
    def __init__(self) -> None:
        pass


b = Box()
setattr(b, "cb", make_adder(3))
x: Any = b
# Correct arity: forwards normally
print(x.cb(1, 2))
# One missing argument: TypeError (old implementation computed silently wrong
try:
    print(x.cb(1))
except TypeError:
    print("too-few")
# One extra argument: TypeError
try:
    print(x.cb(1, 2, 3))
except TypeError:
    print("too-many")


class Hooked:
    def __getattr__(self, name: str) -> Any:
        return self._combine

    def _combine(self, a: int, b: int) -> int:
        return a * b


h: Any = Hooked()
print(h.go(6, 7))
try:
    print(h.go(6))
except TypeError:
    print("bound-too-few")


class Zero:
    def __getattr__(self, name: str) -> Any:
        return self._seven

    def _seven(self) -> int:
        return 7


z: Any = Zero()
print(z.any_name())
# --- expect ---
# 6
# too-few
# too-many
# 42
# bound-too-few
# 7
