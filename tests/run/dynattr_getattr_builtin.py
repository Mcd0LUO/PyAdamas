# P5 wrap-up (dynattr): full resolution of built-in getattr()/hasattr() when the attribute name is a **runtime value**.
#
# Old implementation: non-literal names went straight to pa_attr_get/pa_attr_has -- only looking at the instance dynamic dict.
# So static fields returned default / False, __getattr__ did not participate at all, and hasattr on method names
# was also False (all silent wrong values). Now it uses the same chain as attribute reads:
#   __getattribute__ -> instance dict -> MRO field table -> __getattr__
# getattr without default raises AttributeError on missing attribute; with default returns the default; hasattr recognizes
# both "method names" and "class declares a hook".


class Plain:
    def __init__(self) -> None:
        self.num: int = 7
        self.text: str = "hi"


p = Plain()
k_num = "num"
k_text = "text"
k_missing = "missing"
# Static field: old implementation returned 0 / False (silent wrong values)
print(getattr(p, k_num))
print(getattr(p, k_text))
print(hasattr(p, k_num), hasattr(p, k_text), hasattr(p, k_missing))
print(getattr(p, k_num) + 1)
# No default + missing attribute -> AttributeError (same as CPython)
try:
    print(getattr(p, k_missing))
except AttributeError:
    print("attr-error")
# Default given -> returns default (int / str heap kinds)
print(getattr(p, k_missing, -1))
print(getattr(p, k_missing, "fallback"))


class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def size(self) -> int:
        return self.base * 2

    def __getattr__(self, name: str) -> int:
        return 42


b = Proxy(5)
k_base = "base"
k_nope = "nope"
k_size = "size"
# Static field / __getattr__ / hasattr on method names
print(getattr(b, k_base))
print(getattr(b, k_nope))
print(hasattr(b, k_base), hasattr(b, k_nope), hasattr(b, k_size))
print(getattr(b, k_nope, -1))
print(getattr(b, k_base, -1))
# dict first: a name attached by setattr hits dict and does not fall to __getattr__
setattr(b, "extra", 99)
k_extra = "extra"
print(getattr(b, k_extra), hasattr(b, k_extra))
setattr(b, "extra", 100)
print(getattr(b, k_extra, 0))


class All:
    def __getattribute__(self, name: str) -> int:
        return 9

    def __getattr__(self, name: str) -> int:
        return 42


a = All()
k_any = "anything"
# __getattribute__ overrides all reads (including hasattr: CPython gets 9, no raise -> True)
print(getattr(a, k_any))
print(hasattr(a, k_any))
# --- expect ---
# 7
# hi
# True True False
# 8
# attr-error
# -1
# fallback
# 5
# 42
# True True True
# 42
# 5
# 99 True
# 100
# 9
# True
