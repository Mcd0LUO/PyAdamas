# PEP 758 unparenthesized multi-exception except (except A, B:) IR/asm byte-level pin.
# stage0 builds the unparenthesized type list as TupleExpr; lower emits const.int 0 + per-item
# pa_exc_matches + bin.or; parenthesized old form must stay identical (control branch).
def f(kind: int) -> str:
    try:
        if kind == 1:
            raise ValueError("v")
        if kind == 2:
            raise KeyError("k")
        raise TypeError("t")
    except ValueError, KeyError:
        return "vk"
    except (TypeError, IndexError):
        return "ti"
    return "none"


print(f(0), f(1), f(2), f(3))
