def inner(x: int) -> int:
    if x == 0:
        raise ZeroDivisionError("zero")
    return 10 // x


def outer(x: int) -> str:
    try:
        return "v" + str(inner(x))
    except ZeroDivisionError:
        return "div0"
    finally:
        pass


print(outer(2))
print(outer(0))
try:
    try:
        raise KeyError("k")
    except KeyError:
        raise ValueError("v")
except ValueError as e:
    print("outer", str(e))
