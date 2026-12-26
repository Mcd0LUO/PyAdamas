# 未标注返回的分支同时返回 int 与 float 时保留动态返回，不静默收敛成 float。
def as_int(v: float) -> int:
    return int(v)


def as_float(v: float) -> float:
    return v


def scalar_out(v: float, kind: str):
    if kind == "i":
        return as_int(v)
    return as_float(v)


xs: list = []
xs.append(scalar_out(3.0, "i"))
xs.append(scalar_out(2.5, "f"))
print(xs[0], xs[1])
print(scalar_out(4.0, "i") + 1, scalar_out(1.5, "f") + 0.5)

# --- expect ---
# 3 2.5
# 5 2.0
