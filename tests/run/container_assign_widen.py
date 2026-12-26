# Numeric widening at container assignment boundaries: locals, globals, instance fields and function args.
src: list[int] = [4]
values: list[float] = src
print(values[0] == 4.0)
items: dict[str, int] = {"a": 2}
float_items: dict[str, float] = items
print(float_items["a"] == 2.0)

class Box:
    def __init__(self) -> None:
        self.row: list[float] = []

box = Box()
box.row = src
print(box.row[0] == 4.0)

def widen(xs: list[int]) -> list[float]:
    out: list[float] = xs
    return out

def scalar_arg(xs: list[float]) -> bool:
    return xs[0] == 6.0

print(widen([5])[0] == 5.0)
print(scalar_arg([6]))

# --- expect ---
# True
# True
# True
# True
# True
