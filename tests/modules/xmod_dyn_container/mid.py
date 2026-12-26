# BUG_XMOD_CONTAINER original shape: cross-module unknown container element + dynamic method call.
# Contract requires dynamic values annotated Any; element resolves methods by name at runtime (mono cache).
from defs import Box


def first_get(xs: Any) -> int:
    first = xs[0]
    return first.get()


def only_box(xs: Any) -> int:
    if isinstance(xs[0], Box):
        return xs[0].get()
    return 0
