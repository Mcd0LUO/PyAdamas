# P5（dynattr 收尾）：实例 dict 优先于 __getattr__（CPython 语义）。
#
# P3 的缺口：类同时开了动态 dict 槽（setattr 过非字面量/静态表外的名字）时，
# 直接读缺失属性一律走 __getattr__，dict 里命中的名字被 dunder 的值顶掉。
# CPython 的查找顺序是「实例字典 → 类属性」都缺才走 __getattr__；下面
# 逐条对照。__getattribute__ 覆盖所有读时 dunder 优先，dict 不参与。


class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def __getattr__(self, name: str) -> int:
        return 42


p = Proxy(7)
# 静态字段命中：dunder 不参与
print(p.base)
# 缺失属性：dict 没有 → __getattr__
print(p.nope)
setattr(p, "extra", 99)
# dict 命中：优先于 __getattr__
print(p.extra)
print(p.extra + 1)
# 再次确认未命中的名字仍走 __getattr__
print(p.nope)
# 覆盖写：dict 里是最新值
setattr(p, "extra", 100)
print(p.extra)
print(getattr(p, "extra"))
print(hasattr(p, "extra"))


class All:
    def __init__(self) -> None:
        self.base: int = 1

    def __getattribute__(self, name: str) -> int:
        return 9

    def __getattr__(self, name: str) -> int:
        return 42


a = All()
setattr(a, "extra", 7)
# __getattribute__ 覆盖所有读：静态字段与 dict 命中的名字都返回 9（CPython 同）
print(a.base)
print(a.extra)
print(a.nope)
# --- expect ---
# 7
# 42
# 99
# 100
# 42
# 100
# 100
# True
# 9
# 9
# 9
