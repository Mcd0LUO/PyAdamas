# Three executable counterexamples from recent work: static None representation for Optional[bool] / Optional[float].
# The current ABI still uses False(0) / 0.0 as the None sentinel (no 16-byte or boxed representation yet),
# so None and False/0.0 are indistinguishable in the static domain; the dynamic unknown boundary still rejects with existing diagnostics.
# Also pins that under O2 Optional[float] `is None` and print no longer trigger asm/machine-type errors.
from typing import Optional


def is_none_bool(x: bool | None) -> bool:
    return x is None


def is_none_float(x: float | None) -> bool:
    return x is None


def show_float(x: float | None) -> None:
    print("show", x)


def vals_float(x: float | None) -> float:
    if x is None:
        return -1.0
    return x + 1.0


def to_bool(value: object) -> Optional[bool]:
    return value


print("bool", is_none_bool(None), is_none_bool(False), is_none_bool(True))
print("float", is_none_float(None), is_none_float(0.0), is_none_float(1.5))
show_float(None)
show_float(0.0)
show_float(1.5)
print("vals", vals_float(None), vals_float(0.0), vals_float(1.5))

b: bool | None = False
f: float | None = 0.0
print("local", b is None, f is None)
try:
    to_bool(None)
    print("dynamic-none unexpected")
except TypeError:
    print("dynamic-none blocked")

# --- expect ---
# bool True True False
# float True True False
# show None
# show None
# show 1.5
# vals -1.0 -1.0 2.5
# local True True
# dynamic-none blocked
