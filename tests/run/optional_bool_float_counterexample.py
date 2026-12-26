# 近期三可执行反例：Optional[bool] / Optional[float] 的静态空值表示。
# 当前 ABI 仍以 False(0) / 0.0 作为 None 哨兵（未迁移 16 字节或盒表示），
# 因此 None 与 False/0.0 在静态域不可区分；动态 unknown 边界仍按既有诊断拒绝。
# 同时固定 O2 下 Optional[float] 的 `is None` 与 print 不再触发汇编/机器类型错误。
from typing import Optional


def is_none_bool(x: bool | None) -> bool:
    return x is None


def is_none_float(x: float | None) -> bool:
    return x is None


def show_float(x: float | None) -> None:
    print("show", x)


def vals_float(x: float | None) -> float:
    if x is None:
        return -1.0
    return x + 1.0


def to_bool(value: object) -> Optional[bool]:
    return value


print("bool", is_none_bool(None), is_none_bool(False), is_none_bool(True))
print("float", is_none_float(None), is_none_float(0.0), is_none_float(1.5))
show_float(None)
show_float(0.0)
show_float(1.5)
print("vals", vals_float(None), vals_float(0.0), vals_float(1.5))

b: bool | None = False
f: float | None = 0.0
print("local", b is None, f is None)
try:
    to_bool(None)
    print("dynamic-none unexpected")
except TypeError:
    print("dynamic-none blocked")

# --- expect ---
# bool True True False
# float True True False
# show None
# show None
# show 1.5
# vals -1.0 -1.0 2.5
# local True True
# dynamic-none blocked
