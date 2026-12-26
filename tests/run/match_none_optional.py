# case None on an Optional subject must match an actual None.
# Lowering stripped Optional[T] to T before checking "is the subject type the None class", so
# int|None subjects always took jump_fail and None fell to case _. Non-Optional int subjects
# still do not match None (same as CPython).

def opt_none(x: int | None) -> str:
    match x:
        case None:
            return "none"
        case _:
            return "other"

def opt_zero(x: int | None) -> str:
    match x:
        case 0:
            return "zero"
        case _:
            return "other"

def plain_int(v: int) -> str:
    match v:
        case None:
            return "none-pattern"
        case _:
            return "other"

print(opt_none(None), opt_none(5))
print(opt_zero(0))
print(plain_int(0))
# --- expect ---
# none other
# zero
# other
