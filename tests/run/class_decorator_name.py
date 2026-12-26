# Class decorators receive the real class object at class definition and stay usable.
#
# Historical shape: the selfhost frontend degraded class decorator results to None, printing None for `Box.__name__`
# (C++ printed Box). Here only stable text like __name__ / instance attributes is printed, not
# class repr (pyadamas and CPython differ in class repr format). Output matches CPython 3.14
# byte-for-byte.

calls = 0


def register(cls: object) -> object:
    global calls
    calls = calls + 1
    return cls


def twice(cls: object) -> object:
    global calls
    calls = calls + 1
    return cls


@register
@twice
class Box:
    n: int = 3


print(calls)
print(Box.__name__)
print(Box().n)

# --- expect ---
# 2
# Box
# 3
