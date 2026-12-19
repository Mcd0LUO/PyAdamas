# P4（dynattr）：跨模块 __getattribute__ 派发。CPython 里 __getattribute__
# 会拦截**所有**属性读（含已经存在的字段），所以这里返回 42 时连 p.base
# 读到的也是 42（不是 7）。
#
# 修复前（0.952）：与 __getattr__ 同一条 lower-only needs_dict 缺口（动态
# dict 读缺省 0），且静态字段读直接按偏移取，__getattribute__ 完全没参与。
# 现在：ClassInfo 记录 __getattribute__ 的解析槽（进模块接口，跨模块一致），
# lower 在所有实例属性读之前按槽 VCall obj.__getattribute__(name)。
class Proxy2:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def __getattribute__(self, name: str) -> int:
        return 42


def make(v: int) -> Proxy2:
    return Proxy2(v)
