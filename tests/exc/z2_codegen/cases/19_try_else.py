# Z4: try-else. orelse runs only after the try body completes normally; the exception path skips it.
# The else block is outside the protected region (exceptions cannot jump to it); then fin/end.
def f(n: int) -> str:
    r: str = "none"
    try:
        if n == 1:
            raise ValueError("v")
        r = "body"
    except ValueError:
        r = "caught"
    else:
        r = r + "+else"
    return r


def g(n: int) -> str:
    r: str = "none"
    try:
        if n == 1:
            raise ValueError("v")
        r = "body"
    except ValueError:
        r = "caught"
    else:
        r = r + "+else"
    finally:
        r = r + "+fin"
    return r


print(f(1))
print(f(2))
print(g(1))
print(g(2))

# --- expect ---
# caught
# body+else
# caught+fin
# body+else+fin
