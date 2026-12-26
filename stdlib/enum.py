"""Enum support, split between compile time and runtime.

The compiler intercepts Enum subclasses, giving them real enum semantics:
- `class Color(Enum): RED = 1` yields member objects with .name / .value;
- `Color.RED`, reverse lookup by value `Color(1)`, `for c in Color` /
  list(Color), and `==` / `is` (members are singletons, so `Color.RED is
  Color(1)` is True);
- IntEnum / IntFlag / StrEnum stay int/str subclasses (a member is that int,
  matching CPython);
- Flag keeps the plain class-attribute constant semantics.

The runtime adds auto (a class placeholder), member/nonmember (identity
placeholders), unique/verify and the global_enum decorator names so that
imports resolve. auto()/member()/nonmember() in an enum class body are still
rejected by the compiler while the body is expanded (member values must be int
literals), so nothing is silently computed wrong.

Not supported (parts of CPython's metaclass semantics): aliases (repeated
values are rejected by the compiler), auto(), mixed int/str member values,
Color.__members__, custom __init__/__new__, the functional API, and real
EnumCheck/verify validation.
"""


class Enum:
    pass


class IntEnum(int):
    pass


class Flag:
    pass


class IntFlag(int, Flag):
    pass


class StrEnum(str):
    pass


class EnumMeta:
    pass


class EnumType:
    pass


class auto:
    """auto() placeholder; the compiler currently rejects auto() in an enum class body."""

    value: int

    def __init__(self) -> None:
        self.value = 0


def member(obj: Any) -> Any:
    """member() placeholder (identity); a non-literal member in an enum class body is rejected by the compiler."""
    return obj


def nonmember(obj: Any) -> Any:
    """nonmember() placeholder (identity); member-exclusion semantics are not modelled."""
    return obj


def unique(cls: Any) -> Any:
    """Duplicate-value check placeholder: class-body members are validated at compile time, so the class is returned as-is."""
    return cls


def verify(cls: Any) -> Any:
    """Post-construction check placeholder: the class is returned as-is."""
    return cls


# ---- CPython 3.11+ global_* decorators (subset) ----
# Promotion of members to module scope is done by the compiler (the set of enum
# member names is known at compile time), so these only need to be resolvable and
# to return the class unchanged.
def global_enum(cls: Any) -> Any:
    return cls


def global_enum_repr(cls: Any) -> Any:
    return cls


def global_str(cls: Any) -> Any:
    return cls


def global_flag_repr(cls: Any) -> Any:
    return cls


def global_flag_str(cls: Any) -> Any:
    return cls
