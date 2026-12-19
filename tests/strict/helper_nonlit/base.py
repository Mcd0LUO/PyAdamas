# 供 tests/strict 的跨模块拒绝用例使用的定义模块（不在 strict 循环里：
# 循环只扫 tests/strict/*.py 顶层，子目录不会被当成用例）。


def make_str() -> str:
    return "x" + "y"


def make_int() -> int:
    return 7


Q: int = make_int()


class Base:
    s: str = make_str()


def f(x: int = Q) -> int:
    return x
