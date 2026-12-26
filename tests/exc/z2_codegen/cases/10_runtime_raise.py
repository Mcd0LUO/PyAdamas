# Exceptions raised by the C runtime (pa_raise_c path: IndexError / ZeroDivisionError / KeyError)
# must also be caught by zero-cost try -- these are not raises in generated code but come from
# deep in the C runtime, funneled through exc_longjmp: it picks _Unwind or longjmp by pa_eh_depth.
#
# Shape must satisfy the Z2 gate: not suspendable, single try, catch-all, no return in try body.
def idx_err() -> str:
    xs: list[int] = [1, 2]
    r: str = "none"
    try:
        n: int = xs[5]
        r = "got:" + str(n)
    except Exception as e:
        r = "caught:" + e
    return r


def div_err() -> str:
    r: str = "none"
    try:
        n: int = 1 // 0
        r = "got:" + str(n)
    except Exception as e:
        r = "caught:" + e
    return r


def key_err() -> str:
    d: dict[str, int] = {"a": 1}
    r: str = "none"
    try:
        n: int = d["nope"]
        r = "got:" + str(n)
    except Exception as e:
        r = "caught:" + e
    return r


print(idx_err())
print(div_err())
print(key_err())

# --- expect ---
# caught:list index out of range
# caught:integer division or modulo by zero
# caught:key not found
