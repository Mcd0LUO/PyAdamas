# P4（dynattr）：跨模块 __getattr__ 派发。定义模块的类实现 __getattr__，
# 导入方读缺失属性时运行期按方法槽调用它（CPython 语义）。
#
# 修复前（0.952）：typecheck 因 __getattr__ 放行缺失属性读，lower 只在
# expr_assign.cpp 的 attr-read-fallback 里补 needs_dict 并降级成 pa_attr_get
# （动态 dict 读缺省 0）—— __getattr__ 的返回值被静默吞掉。
# 现在：ClassInfo 记录 __getattr__ 的解析槽（进模块接口，跨模块一致），
# lower 在静态成员缺失时按槽 VCall obj.__getattr__(name)。
class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def __getattr__(self, name: str) -> int:
        return 42


def make(v: int) -> Proxy:
    return Proxy(v)
