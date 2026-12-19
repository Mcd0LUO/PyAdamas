# 0.864（BUG_XMOD_CALLBACK）：回调经过「unknown 调用约定」时 float 不能按位模式直传。
# 0.870 契约迁移：回调参数显式 Any（契约放行；调用点仍按 unknown 域装箱/解盒）。
def apply(fn: Any, a: float, b: float) -> float:
    return fn(a, b)


def lam(x: Any, y: Any) -> float:
    return float(x) + float(y)
