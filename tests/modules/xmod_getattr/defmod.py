# P4 (dynattr): cross-module __getattr__ dispatch. The defining class implements
# __getattr__; the importer invokes it via the method slot at runtime (CPython semantics).
#
# Before: typecheck allowed missing-attr reads due to __getattr__, while lower only
# patched needs_dict in expr_assign.cpp's attr-read-fallback and lowered to pa_attr_get
# (dynamic dict read defaults to 0), silently swallowing __getattr__'s return value.
# Now: ClassInfo records the __getattr__ resolution slot (in the module interface),
# and lower emits VCall obj.__getattr__(name) when a static member is missing.
class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def __getattr__(self, name: str) -> int:
        return 42


def make(v: int) -> Proxy:
    return Proxy(v)
