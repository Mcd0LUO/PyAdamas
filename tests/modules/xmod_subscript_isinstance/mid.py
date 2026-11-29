# 0.861：isinstance 的窄化主体是**下标表达式**时也要窄化（BUG_XMOD_SUBSCRIPT）。
# 条件里写 `isinstance(xs[0], Box)`、body 里重新求 `xs[0].get()`：两个下标是不同的
# AST 节点，类型检查按「名字[下标]」建键，body 里查同一张表拿到 Box。
from defs import Box


def f_lit(xs) -> int:
    if isinstance(xs[0], Box):
        return xs[0].get()
    return 0


def f_var(xs, i) -> int:
    if isinstance(xs[i], Box):
        return xs[i].get()
    return 0


def f_tern(xs) -> int:
    return xs[0].get() if isinstance(xs[0], Box) else 0
