# PEP 758 -- except can list multiple exceptions without parentheses (3.14 syntax).
def f(kind: int) -> str:
    try:
        if kind == 1:
            raise ValueError("v")
        raise KeyError("k")
    except ValueError, KeyError:
        return "caught"
    return "none"

print(f(1), f(2))

# --- expect ---
# caught caught
