# Optional[int] uses the immortal pa_dyn_none() singleton so None and 0 are
# distinct across dynamic/static boundaries (matching CPython).  Optional[bool]
# and Optional[float] still keep a machine-word sentinel, so a tagged dynamic
# None entering those slots raises TypeError.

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

try:
    to_bool(source(None))
except BaseException as exc:
    print("bool-none", type(exc).__name__, str(exc))

try:
    to_float(source(None))
except BaseException as exc:
    print("float-none", type(exc).__name__, str(exc))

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
# bool-none TypeError cannot convert None to Optional[bool]: False is the static null sentinel; keep the value as object/unknown or use a tagged container
# float-none TypeError cannot convert None to Optional[float]: 0.0 is the static null sentinel; keep the value as object/unknown or use a tagged container
# str-int TypeError expected str or None when converting to Optional[str]
# str-none None
# str-empty 
# int-zero-sentinel False True
# bool-false-sentinel True True
# float-zero-sentinel True True
