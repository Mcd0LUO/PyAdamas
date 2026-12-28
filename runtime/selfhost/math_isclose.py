# Scalar leaf kernel matching pa_math_isclose in runtime/rt_math.c.
# Returns -1 when either tolerance is negative (C raises ValueError), else 0 or 1.
def rt_math_isclose(a: float, b: float, rel_tol: float, abs_tol: float) -> int:
    if rel_tol < 0.0 or abs_tol < 0.0:
        return -1
    if a == b:
        return 1
    inf = 1.7976931348623157e308 * 2.0
    if a == inf or a == -inf or b == inf or b == -inf:
        return 0
    diff = a - b
    if diff < 0.0:
        diff = -diff
    aa = a if a >= 0.0 else -a
    ab = b if b >= 0.0 else -b
    mag = aa if aa >= ab else ab
    rel = rel_tol * mag
    tol = rel if rel > abs_tol else abs_tol
    return 1 if diff <= tol else 0
