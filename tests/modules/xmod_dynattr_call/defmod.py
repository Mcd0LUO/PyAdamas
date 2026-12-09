# P5（dynattr 收尾）：跨模块动态属性协议。定义模块的类带 __getattr__ / 动态
# dict 槽（needs_dict 进模块接口，导入方按同一槽位派发）；导入方做
# 「dict 优先读」「缺失属性读」「方法调用点派发」三类操作。
class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base
        # 定义模块自己 setattr 过静态表外的名字 → 类开动态 dict 槽。
        setattr(self, "fromdef", 10)

    def __getattr__(self, name: str) -> int:
        return 42


class CallProxy:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def _impl(self, n: int) -> int:
        return self.base + n

    def __getattr__(self, name: str) -> Callable[[int], int]:
        return self._impl


def make(v: int) -> Proxy:
    return Proxy(v)


def make_call(v: int) -> CallProxy:
    return CallProxy(v)