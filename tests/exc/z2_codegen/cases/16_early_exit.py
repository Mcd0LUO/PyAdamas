# Z4: early exit through the protected region. When return/break/continue leave the try body
# early, emit_cleanup_exits first does pa_eh_leave (exit table-driven unwind region), then
# clears temporaries by watermark. Without it pa_eh_depth stays > 0 and later exceptions wrongly use _Unwind.
def f(n: int) -> str:
    try:
        if n == 1:
            return "early"
        if n == 2:
            raise ValueError("v")
    except ValueError:
        return "caught"
    return "late"


def g() -> str:
    out: str = ""
    i: int = 0
    while i < 5:
        try:
            if i == 2:
                break
            out = out + str(i)
        except ValueError:
            out = out + "E"
        i += 1
    return out


print(f(1))
print(f(2))
print(f(3))
print(g())

# --- expect ---
# early
# caught
# late
# 01
