# 0.861：isinstance 的窄化主体是**下标表达式**时也要窄化（BUG_XMOD_SUBSCRIPT）。
# 0.870 契约迁移：动态输入显式 Any。
from defs import Box


def f_lit(xs: Any) -> int:
    if isinstance(xs[0], Box):
        return xs[0].get()
    return 0


def f_var(xs: Any, i: Any) -> int:
    if isinstance(xs[i], Box):
        return xs[i].get()
    return 0


def f_tern(xs: Any) -> int:
    return xs[0].get() if isinstance(xs[0], Box) else 0
