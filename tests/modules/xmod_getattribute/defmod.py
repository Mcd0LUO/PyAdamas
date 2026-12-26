# P4 (dynattr): cross-module __getattribute__ dispatch. In CPython __getattribute__
# intercepts all attribute reads (including existing fields), so returning 42 makes
# even p.base read as 42 (not 7).
#
# Before: same lower-only needs_dict gap as __getattr__ (dynamic dict read defaults
# to 0), and static field reads used offsets, so __getattribute__ never participated.
# Now: ClassInfo records the __getattribute__ resolution slot (in the module interface),
# and lower emits VCall obj.__getattribute__(name) before every instance attribute read.
class Proxy2:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def __getattribute__(self, name: str) -> int:
        return 42


def make(v: int) -> Proxy2:
    return Proxy2(v)
