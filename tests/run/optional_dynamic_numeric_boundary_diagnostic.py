# Numeric optionals preserve tagged None, but unrelated types must still fail.

from typing import Optional


def source(value: object) -> object:
    return value


def to_int(value: object) -> Optional[int]:
    return value


def to_bool(value: object) -> Optional[bool]:
    return value


def to_float(value: object) -> Optional[float]:
    return value


def to_str(value: object) -> Optional[str]:
    return value


print("int-none", to_int(source(None)))

print("bool-none", to_bool(source(None)) is None)
print("float-none", to_float(source(None)) is None)

try:
    to_str(source(0))
except BaseException as exc:
    print("str-int", type(exc).__name__, str(exc))

print("str-none", to_str(source(None)))
print("str-empty", to_str(source("")))
print("int-zero-sentinel", to_int(source(0)) is None, to_int(source(0)) == 0)
print("bool-false-sentinel", to_bool(source(False)) is None, to_bool(source(False)) == 0)
print("float-zero-sentinel", to_float(source(0.0)) is None, to_float(source(0.0)) == 0.0)

# --- expect ---
# int-none None
# bool-none True
# float-none True
# str-int TypeError expected str or None when converting to Optional[str]
# str-none None
# str-empty 
# int-zero-sentinel False True
# bool-false-sentinel False True
# float-zero-sentinel False True
