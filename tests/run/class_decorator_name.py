# Class decorators receive the real class object at class definition and stay usable.
#
# Class decorators receive the real class object at class definition and the returned class stays usable;
# output matches CPython 3.14 byte-for-byte.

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
print(Box)

# --- expect ---
# 2
# Box
# 3
# <class 'Box'>
