# BUG_XMOD_CONTAINER 的 workaround 回归：未知形参的容器元素 + 局部变量，**加类型标注**
# 后降级层能生成 vcall。另一条路是给形参加容器标注（xs: list[Box]）。
# 0.870 契约迁移：明确接受动态值的地方标 Any。
from defs import Box


def f_annot(xs: Any) -> int:
    first: Box = xs[0]
    return first.get()


def f_param(xs: list[Box]) -> int:
    first = xs[0]
    return first.get()
