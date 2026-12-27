# pyadamas: strict-contract
# 0.870 (M2): legal uses of explicit Any in contract mode -- parameters, returns, class fields.
# Deliberately no typing import: annotation parsing recognizes the names `Any`/`object`.
class Holder:
    v: Any

    def __init__(self, v: Any) -> None:
        self.v = v


def passthrough(x: Any) -> Any:
    return x


def typed(a: int, b: int) -> int:
    return a + b

h = Holder(9)
print(typed(2, 3))
print(passthrough(7))
print(h.v)

# --- expect ---
# 5
# 7
# 9
