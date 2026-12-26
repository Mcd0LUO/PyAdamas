# Z3: exception across a function boundary + typed catch. When the caller's except does not
# match the callee's raised type, unwinding must continue outward -- pa_eh_rethrow restarts phase 1.
def inner(n: int) -> str:
    r: str = "none"
    try:
        if n == 1:
            raise ValueError("v")
        if n == 2:
            raise KeyError("k")
        r = "inner-ok"
    except KeyError:
        r = "inner-KE"
    return r


def outer(n: int) -> str:
    r: str = "none"
    try:
        r = inner(n)
    except ValueError:
        r = "outer-VE"
    return r


print(outer(1))
print(outer(2))
print(outer(3))

# --- expect ---
# outer-VE
# inner-KE
# inner-ok
