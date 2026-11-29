# 0.864（BUG_XMOD_CALLBACK）：回调经过「unknown 调用约定」时 float 不能按位模式直传。
# 本模块被入口 import：apply 的 fn 是 unknown 形参，调用点把 float 实参装箱（CPYFLOAT），
# 被调 lambda 用 float(x) 解盒；返回值按 unknown 域装箱回来。
def apply(fn, a: float, b: float) -> float:
    return fn(a, b)


def lam(x, y):
    return float(x) + float(y)
