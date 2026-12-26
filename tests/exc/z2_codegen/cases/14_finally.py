# Z4: finally. The normal path runs finalbody once outside the protected region; the exception
# path runs finalbody in the landing pad then rethrows. Each path inlines its own copy, no double run.
def normal() -> str:
    log: str = ""
    try:
        log = log + "T"
    finally:
        log = log + "F"
    return log


def caught() -> str:
    log: str = ""
    try:
        raise ValueError("v")
    except ValueError:
        log = log + "C"
    finally:
        log = log + "F"
    return log


print(normal())
print(caught())

# --- expect ---
# TF
# CF
