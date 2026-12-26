# Union types (positive semantics after the Bug A fix):
#   * int member accepts int (also bool, bool is a subtype of int);
#   * int | float is still float (numeric tower join, implicit int->float promotion unchanged);
#   * union members that are local classes check by class (subclasses can enter the base class member).
def take_int_str(x: int | str) -> int:
    return 1

def take_int_float(x: int | float) -> float:
    return x

class Box:
    v: int
    def __init__(self, v: int) -> None:
        self.v = v

def take_box_int(x: Box | int) -> int:
    return 0

print(take_int_str(3), take_int_str("s"))
print(take_int_float(1) == 1.0, take_int_float(1.5))
print(take_box_int(Box(1)), take_box_int(2))

a: int | str = 7
a = "ok"
print(a)

b: int | float = 2
print(b + 0.5)
# --- expect ---
# 1 1
# True 1.5
# 0 0
# ok
# 2.5
