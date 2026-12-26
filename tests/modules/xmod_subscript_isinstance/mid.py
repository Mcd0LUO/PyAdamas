# isinstance narrowing must also apply when the subject is a subscript expression (BUG_XMOD_SUBSCRIPT).
# Contract migration: dynamic input is explicit Any.
from defs import Box


def f_lit(xs: Any) -> int:
    if isinstance(xs[0], Box):
        return xs[0].get()
    return 0


def f_var(xs: Any, i: Any) -> int:
    if isinstance(xs[i], Box):
        return xs[i].get()
    return 0


def f_tern(xs: Any) -> int:
    return xs[0].get() if isinstance(xs[0], Box) else 0
