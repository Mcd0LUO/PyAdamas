# Cross-module class + unknown param + isinstance narrowing + method call (BUG_XMOD_METHOD).
# Contract migration: dynamic input is explicit Any (still a static vcall after narrowing).
from defs import Box


def use(x: Any) -> int:
    if isinstance(x, Box):
        return x.get()
    return 0
