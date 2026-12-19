# expect: 'Plain' object has no attribute 'missing'
# 反例（P4 dynattr）：只有定义了 __getattr__/__getattribute__ 的类才走动态
# 属性派发；普通类读缺失属性仍在 check 阶段报错，不能被这套机制吞掉。
class Proxy:
    def __getattr__(self, name: str) -> int:
        return 42

    def __getattribute__(self, name: str) -> int:
        return 42


class Plain:
    x: int

    def __init__(self) -> None:
        self.x = 1


p = Plain()
print(p.missing)
