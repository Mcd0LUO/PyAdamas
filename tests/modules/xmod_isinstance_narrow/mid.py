# 跨模块类 + unknown 形参 + isinstance 窄化 + 方法调用（0.859 修 BUG_XMOD_METHOD）。
# 0.870 契约迁移：动态输入显式 Any（窄化后仍是静态 vcall）。
from defs import Box


def use(x: Any) -> int:
    if isinstance(x, Box):
        return x.get()
    return 0
