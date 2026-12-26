# Z4: nested try. Multiple protected regions in one function merge into one LSDA (several
# call-site entries) sharing one landing pad dispatch entry. If the inner handler does not
# match, pa_eh_rethrow restarts phase 1 and the outer handler can still catch.
def f(n: int) -> str:
    r: str = "none"
    try:
        try:
            if n == 1:
                raise ValueError("v")
            if n == 2:
                raise KeyError("k")
            r = "inner-ok"
        except KeyError:
            r = "inner-KE"
    except ValueError:
        r = "outer-VE"
    return r


print(f(1))
print(f(2))
print(f(3))

# --- expect ---
# outer-VE
# inner-KE
# inner-ok
