# 跨模块类 + unknown 形参 + isinstance 窄化 + 方法调用（0.859 修 BUG_XMOD_METHOD）。
# 中间模块通过接口看到 defs.Box，形参 x 是 unknown；真值分支按 isinstance 收窄到 Box 后
# 降级层才能生成 vcall（此前报 method 'get' is not supported by the code generator yet）。
from defs import Box


def use(x):
    if isinstance(x, Box):
        return x.get()
    return 0
