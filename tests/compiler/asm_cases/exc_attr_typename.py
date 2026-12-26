# exception value attributes: e.args / str(e) / type(e).__name__ (dynamic real class name).
def f(n: int) -> int:
    try:
        if n == 0:
            raise IndexError("i0")
        raise ValueError("v1")
    except (IndexError, ValueError) as e:
        print(type(e).__name__, len(e.args), str(e))
    return n


print(f(0))
print(f(1))