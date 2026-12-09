# P4（dynattr）：同模块（非跨模块）的 __getattr__ / __getattribute__ 派发。
# 跨模块一致性由 tests/modules/xmod_getattr、xmod_getattribute 覆盖；
# 本用例覆盖 classdef 里对本地类计算解析槽的那条路径。
class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def __getattr__(self, name: str) -> int:
        return 42


p = Proxy(7)
# 静态字段命中：__getattr__ 不参与
print(p.base)
# 缺失属性：运行期调用 __getattr__ -> 42（不再是动态 dict 缺省 0）
print(p.nope)
print(p.nope + 5)


class All:
    def __init__(self) -> None:
        self.x: int = 1

    def __getattribute__(self, name: str) -> int:
        return 9


a = All()
# __getattribute__ 覆盖所有读：已有字段 x 也被拦截
print(a.x)
print(a.zzz)
print(a.zzz * 2)
# CPython: All 的 __getattribute__ 返回 9，所以 a.x 不是 1
# --- expect ---
# 7
# 42
# 47
# 9
# 9
# 18
