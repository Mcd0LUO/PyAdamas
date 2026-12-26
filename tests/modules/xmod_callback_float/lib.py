# BUG_XMOD_CALLBACK: floats must not pass bitwise through the unknown calling convention.
# Contract migration: callback params are explicit Any (call sites still box/unbox in unknown domain).
def apply(fn: Any, a: float, b: float) -> float:
    return fn(a, b)


def lam(x: Any, y: Any) -> float:
    return float(x) + float(y)
