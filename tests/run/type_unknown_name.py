# type(x).__name__ supports unknown/class instance values: returns type name by runtime value type.
class A:
    pass


def f(x):
    return type(x).__name__


def is_int(x):
    return type(x) == int


print(f(1), f(3.5), f("a"), f(None), f(True), f([1]), f({"a": 1}), f(A()))
print(is_int(1), is_int("a"), type(1) == int, type(1) == str)

# --- expect ---
# int float str NoneType bool list dict A
# True False True False
