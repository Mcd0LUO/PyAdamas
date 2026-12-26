# OPEN_BUGS A2 regression: method calls on Any / list[Any] container elements use dynamic dispatch.
class Box:
    v: int
    def __init__(self, v: int) -> None:
        self.v = v
    def get(self) -> int:
        return self.v

def take_any(xs: Any) -> int:
    first = xs[0]
    return first.get()

def take_list(xs: list[Any]) -> int:
    return xs[0].get()

print(take_any([Box(42)]))
print(take_list([Box(7)]))

# --- expect ---
# 42
# 7
