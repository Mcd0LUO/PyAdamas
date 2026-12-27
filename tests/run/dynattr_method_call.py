# P5 (dynattr wrap-up): method call site dispatch (CPython semantics).
#
# When obj.m(...) does not find m in the static method table, CPython does 'get attribute -> call the value':
# instance dict first, then __getattr__/__getattribute__ on a miss. P3's gap was reporting
# 'object has no method' directly; __getattr__ did not participate at call sites at all.
from typing import Any


def answer() -> int:
    return 7


class Proxy:
    def __init__(self) -> None:
        self.base: int = 1

    def _impl(self, n: int) -> int:
        return self.base + n

    # Returns a callable object: the annotation gives the callee's signature; the call site binds arguments / takes the return type from it
    def __getattr__(self, name: str) -> Callable[[int], int]:
        return self._impl


p = Proxy()
print(p.compute(41))


class Calc:
    def __getattr__(self, name: str) -> Any:
        return self._add

    def _add(self, a: int, b: int) -> int:
        return a + b


c = Calc()
# Any return: arguments forward as machine words (static type unknown, parameter types unavailable)
print(c.total(20, 22))


class Holder:
    def __getattr__(self, name: str) -> Any:
        return answer


h = Holder()
print(h.get())


class Dyn:
    def __getattr__(self, name: str) -> Any:
        return 0


d = Dyn()
# Callable object in the instance dict: method call sites take the dict first too
setattr(d, "run", answer)
print(d.run())


class Hooked:
    def __getattribute__(self, name: str) -> Any:
        if name == "size":
            return answer
        return 0


hh = Hooked()
# __getattribute__ overrides every read: the call site gets the value it returns too
print(hh.size())
# --- expect ---
# 42
# 42
# 7
# 7
# 7
