# Bare raise: while handling the inner try, the function is called by its caller from an
# except body, so the current exception context comes from the caller. The new path must use
# pa_eh_reraise (the _Unwind bare raise) and must not degrade to longjmp.
def reraiser() -> None:
    try:
        raise
    except Exception as e:
        print("inner", e)

def outer() -> None:
    try:
        raise ValueError("boom")
    except Exception:
        reraiser()

outer()

# --- expect ---
# inner boom
