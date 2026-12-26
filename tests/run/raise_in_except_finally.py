# A raise in an except body (explicit or bare re-raise) must run this try's finally first.
# Entering the handler already pa_eh_leave'd out of the protected region, so a raise in the handler body does not go through
# this try's landing pad, so finally runs via the inline body registered when lowering the handler body.


def explicit() -> None:
    try:
        raise ValueError("v")
    except ValueError:
        raise KeyError("k")
    finally:
        print("A-fin")


def bare() -> None:
    try:
        raise ValueError("v")
    except ValueError:
        raise
    finally:
        print("B-fin")


def nested() -> None:
    try:
        try:
            raise ValueError("v")
        except ValueError:
            raise KeyError("k")
        finally:
            print("C-inner-fin")
    finally:
        print("C-outer-fin")


def from_cause() -> None:
    try:
        raise ValueError("v")
    except ValueError as e:
        raise KeyError("k") from e
    finally:
        print("D-fin")


def ret_in_except() -> int:
    try:
        raise ValueError("v")
    except ValueError:
        return 7
    finally:
        print("E-fin")


for fn in (explicit, bare, nested, from_cause):
    try:
        fn()
    except BaseException as e:
        print("caught", type(e).__name__)
print(ret_in_except())
# --- expect ---
# A-fin
# caught KeyError
# B-fin
# caught ValueError
# C-inner-fin
# C-outer-fin
# caught KeyError
# D-fin
# caught KeyError
# E-fin
# 7
