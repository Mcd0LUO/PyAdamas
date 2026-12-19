"""enum 模块的 pyadamas 子集（纯 pyadamas 源码，随编译器分发）。

编译期支持 Enum 子类的真正枚举语义（class 语句被编译器拦截，成员变成成员对象）：
- `class Color(Enum): RED = 1`：成员对象有 `.name` / `.value`；
- `Color.RED`、`Color(1)` 按值反查、`for c in Color` / `list(Color)`、
  `==` / `is`（成员是单例，`Color.RED is Color(1)` 为 True）；
- `IntEnum` / `IntFlag` / `StrEnum` 仍是 int/str 子类（成员就是 int，与 CPython 一致）；
- `Flag` 保持旧的类属性常量语义。

运行期补充了 auto（类占位）、member/nonmember（恒等占位）、unique/verify、
global_enum 等装饰器名字以便 import；其中 auto()/member()/nonmember() 出现在
枚举类体时仍由编译器在类体展开阶段明确报错（成员值必须是 int 字面量），
不会静默算错。

限制（CPython 的元类语义里暂不支持的部分）：别名（重复值，编译器拒绝）、
`auto()`、混合 int/str 成员值、`Color.__members__`、自定义 `__init__`/`__new__`、
按名字拼接的枚举（functional API）、EnumCheck/verify 的真实校验。
"""


class Enum:
    pass


class IntEnum(int):
    pass


class Flag:
    pass


class IntFlag(int, Flag):
    pass


class StrEnum(str):
    pass


class EnumMeta:
    pass


class EnumType:
    pass


class auto:
    """auto() 占位；编译器目前拒绝枚举类体里的 auto()（见模块 docstring）。"""

    value: int

    def __init__(self) -> None:
        self.value = 0


def member(obj: Any) -> Any:
    """member() 占位（恒等）；枚举类体里的非字面量成员由编译器拒绝。"""
    return obj


def nonmember(obj: Any) -> Any:
    """nonmember() 占位（恒等）；运行期不建模成员排除语义。"""
    return obj


def unique(cls: Any) -> Any:
    """重复值校验占位：类体成员在编译期已校验，直接返回类。"""
    return cls


def verify(cls: Any) -> Any:
    """构造后校验占位：直接返回类。"""
    return cls


# ---- 0.570：CPython 3.11+ 的 global_* 装饰器（子集） ----
# 成员提升到模块作用域由**编译器**完成（enum 成员的名称集合是编译期已知的），
# 这里只需要让装饰器可解析、返回原类。
def global_enum(cls: Any) -> Any:
    return cls


def global_enum_repr(cls: Any) -> Any:
    return cls


def global_str(cls: Any) -> Any:
    return cls


def global_flag_repr(cls: Any) -> Any:
    return cls


def global_flag_str(cls: Any) -> Any:
    return cls
