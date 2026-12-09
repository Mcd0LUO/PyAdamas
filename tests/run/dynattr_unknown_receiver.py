# P5（dynattr 收尾）：unknown 静态类型接收者的运行期属性钩子。
#
# `x: Any = obj` 之后所有读取都走 pa_dyn_get_attr（运行期按名字查 MRO 字段表）。
# P3 的缺口：这条路径只有字段查询，既不看实例 dict，也不调 __getattr__，
# 于是「Any 变量上的动态属性」比「已知类型变量」少一截语义。
from typing import Any


class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def __getattr__(self, name: str) -> int:
        return 42


p = Proxy(5)
x: Any = p
# 字段：旧路径（MRO 字段表）
print(x.base)
# 缺失属性：运行期 __getattr__ 钩子
print(x.nope)
print(x.nope + 5)
# 实例 dict 优先：typed 接收者上 setattr 后，Any 变量读同一个实例
setattr(p, "extra", 99)
print(x.extra)
print(x.extra + 1)


class Plain:
    def __init__(self) -> None:
        self.v: int = 3


q = Plain()
setattr(q, "w", 4)
y: Any = q
print(y.v)
# 没有 __getattr__ 的类：Any 变量上的 dict 命中也应读到（旧实现 AttributeError）
print(y.w)
print(y.w + 1)


class All:
    def __getattribute__(self, name: str) -> int:
        return 9

    def __getattr__(self, name: str) -> int:
        return 42


a = All()
setattr(a, "extra", 7)
z: Any = a
# __getattribute__ 覆盖所有读：Any 路径同样以它为准（dict/getattr 都不参与）
print(z.anything)
print(z.extra)
# --- expect ---
# 5
# 42
# 47
# 99
# 100
# 3
# 4
# 5
# 9
# 9
