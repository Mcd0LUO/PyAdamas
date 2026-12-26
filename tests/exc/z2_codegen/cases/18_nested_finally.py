# Z4: nested + finally. An exception raised by the inner try/finally passes through finally and
# is caught by the outer try/except; the finally body runs before propagation and only once.
def inner() -> str:
    log: str = ""
    try:
        raise ValueError("v")
    finally:
        log = log + "F"
    return log


def outer() -> str:
    r: str = "none"
    try:
        r = inner()
    except ValueError:
        r = "caught"
    return r


print(outer())

# --- expect ---
# caught
