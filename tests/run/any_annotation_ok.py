# pyadamas: strict-contract
# 0.870（M2）：显式 Any 在契约模式下的合法用法——参数、返回、类字段。
# 故意不 import typing：注解解析按名字 `Any`/`object` 识别。
class Holder:
    v: Any

    def __init__(self, v: Any) -> None:
        self.v = v


def passthrough(x: Any) -> Any:
    return x


def typed(a: int, b: int) -> int:
    return a + b

h = Holder(9)
print(typed(2, 3))
print(passthrough(7))
print(h.v)

# --- expect ---
# 5
# 7
# 9
