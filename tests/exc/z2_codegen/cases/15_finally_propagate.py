# Z4: try/finally with no except -- the exception must pass through finally and keep
# propagating to the caller's except. The finally body runs before the exception propagates.
def f() -> str:
    log: str = ""
    try:
        raise ValueError("v")
    finally:
        log = log + "F"
    return log


def g() -> str:
    r: str = "none"
    try:
        r = f()
    except ValueError:
        r = "caught"
    return r


print(g())

# --- expect ---
# caught
