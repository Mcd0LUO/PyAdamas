# Float truthiness must not depend on basic-block layout: NaN is true, +/-0.0 are false.
# Regression for the x86 O2/O3 branch-elision bug that treated NaN as false when the
# false edge was the fallthrough block.
def if_true(x: float) -> int:
    if x:
        return 7
    return 9


def if_else(x: float) -> int:
    if x:
        return 7
    else:
        return 9


def if_work(x: float) -> int:
    r = 0
    if x:
        r = 7
        r = r + 1
    else:
        r = 9
        r = r + 1
    return r


def bool_val(x: float) -> bool:
    return bool(x)


def not_val(x: float) -> bool:
    return not x


def ne_zero(x: float) -> bool:
    return x != 0.0


def eq_zero(x: float) -> bool:
    return x == 0.0


vals: list[float] = [0.0, -0.0, 1.5, -2.5, float("nan")]
for v in vals:
    print(if_true(v), if_else(v), if_work(v), bool_val(v), not_val(v), ne_zero(v), eq_zero(v))
print(1 if float("nan") else 0)
print(bool(float("nan")), bool(-0.0), bool(0.0), not float("nan"), not -0.0)
# --- expect ---
# 9 9 10 False True False True
# 9 9 10 False True False True
# 7 7 8 True False True False
# 7 7 8 True False True False
# 7 7 8 True False True False
# 1
# True False False False True
