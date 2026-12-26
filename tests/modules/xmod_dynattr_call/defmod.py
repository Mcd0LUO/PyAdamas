# P5 (dynattr wrap-up): cross-module dynamic attribute protocol. The defining class
# has __getattr__ and a dynamic dict slot (needs_dict in module interface; importer
# dispatches on the same slot), covering dict-first read, missing-attr read, method call.
class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base
        # The defining module setattr's a name outside the static table -> dynamic dict slot.
        setattr(self, "fromdef", 10)

    def __getattr__(self, name: str) -> int:
        return 42


class CallProxy:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def _impl(self, n: int) -> int:
        return self.base + n

    def __getattr__(self, name: str) -> Callable[[int], int]:
        return self._impl


def make(v: int) -> Proxy:
    return Proxy(v)


def make_call(v: int) -> CallProxy:
    return CallProxy(v)