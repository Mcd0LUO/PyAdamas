# pyadamas: strict-contract
# 0.869（M2 起步）：显式 Any 标注在契约模式下放行（参数与返回都允许动态值）。
# 故意不 import typing：注解解析按名字 `Any`/`object` 识别，避免把 stdlib 拖进契约迁移范围。
def passthrough(x: Any) -> Any:
    return x


def typed(a: int, b: int) -> int:
    return a + b

print(typed(2, 3))
print(passthrough(7))

# --- expect ---
# 5
# 7
