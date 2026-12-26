# join(int, bool) should be int, not float: bool is a subtype of int.
# Previously Bool did not enter the integer promotion branch and fell to t_float(): x * 2 printed 2.0,
# and return 7 if c else True in a -> int function failed to compile
# (declared to return 'int', got 'float').

def pick(c: bool) -> int:
    return 7 if c else True

def show(c: bool) -> None:
    x = 1 if c else True
    print(x * 2, x + 1)

def mixed(c: bool) -> None:
    y = True if c else 2
    print(y * 2)

print(pick(True), pick(False))
show(True)
show(False)
mixed(True)
mixed(False)
# --- expect ---
# 7 1
# 2 2
# 2 2
# 2
# 4
