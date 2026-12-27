# str/print of enum members: CPython uses `ClassName.member`.
#
# It used to always take the default `<ClassName object>` -- measured `print(Color.RED)` printed
# `<Color object>`, and `str(Color.RED)` likewise: a **silent wrong value**.
#
# Fix: enum member objects are compiler-generated instances with `name` / `value` fields
# (EnumMember construction in lower/class.cpp). `class_default_str` for an `is_enum` class
# reads the `name` field at runtime and concatenates it with the class name via StrConcat (StrConcat is a pure function and does
# not take ownership of arguments, so borrowed references work directly). print's two default paths (stdout / file)
# also go through `class_default_str`.
from enum import Enum


class Color(Enum):
    RED = 1
    GREEN = 2


print(Color.RED)
print(str(Color.GREEN))
print('{}'.format(Color.RED))
print(Color.RED.name, Color.RED.value)


class Plain:
    pass


# Non-enum classes keep the default description (both sides non-empty is enough; the exact formats differ: CPython is
# `<__main__.Plain object>`, PyAdamas is `<Plain object>`)
print(len(str(Plain())) > 0)

# repr: CPython is `<ClassName.member: value>`.
# value only handles int / float (almost all enum values are these); other types fall back to the default description.
print(repr(Color.RED))
print('{!r}'.format(Color.GREEN))
print('{!r:>18}'.format(Color.RED))

# --- expect ---
# Color.RED
# Color.GREEN
# Color.RED
# RED 1
# True
# <Color.RED: 1>
# <Color.GREEN: 2>
#     <Color.RED: 1>
