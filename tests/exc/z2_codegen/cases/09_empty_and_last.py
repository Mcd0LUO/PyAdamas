# Empty try body (pass), and try as the function's last statement: the protected region may hold
# only one jump, or adjacent begin/end labels. LSDA must still be emitted; landing pad must not skew control.
def empty_try() -> None:
    try:
        pass
    except Exception:
        print("never")
    print("empty ok")


def last_try() -> None:
    try:
        raise ValueError("last")
    except Exception as e:
        print("caught", e)


def last_quiet(n: int) -> None:
    try:
        if n == 5:
            raise KeyError("k")
    except Exception:
        print("quiet caught")


empty_try()
last_try()
last_quiet(5)
last_quiet(1)

# --- expect ---
# empty ok
# caught last
# quiet caught
