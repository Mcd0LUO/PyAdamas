# longjmp restores callee-saved registers to their setjmp-time values. A variable written in a try inside a
# loop body that the loop head reads again cannot be promoted to a register -- otherwise the back-edge iteration
# reads the pre-rollback old value (silent miscompute, no error).
def loop_carried() -> int:
    x: int = 0
    i: int = 0
    out: int = 0
    while i < 3:
        out = out * 10 + x
        try:
            x = i + 1
            if i == 1:
                raise ValueError("boom")
        except ValueError:
            pass
        i = i + 1
    return out


# Write inside the protected region + read outside it (forward block order)
def write_in_try() -> int:
    v: int = 0
    try:
        v = 42
        raise KeyError("k")
    except KeyError:
        pass
    return v


# Write inside the protected region + read in except
def read_in_except() -> int:
    x: int = 0
    try:
        x = 777
        raise ValueError("boom")
    except ValueError:
        return x + 1
    return -1


print(loop_carried())
print(write_in_try())
print(read_in_except())

# --- expect ---
# 12
# 42
# 778
