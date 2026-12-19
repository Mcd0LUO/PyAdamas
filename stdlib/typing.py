"""typing 模块的 pyadamas 子集（纯 pyadamas 源码，随编译器分发）。

PyAdamas 的注解解析器**按名字**识别常用 typing 名字（List/Dict/Tuple/Set/
Optional/Union/Sequence/Iterable/Iterator/Mapping/Any 等），见
src/typecheck/typecheck.cpp 的 parse_annotation：这些名字出现在函数/变量/字段标注里
时会被直接映射成内部类型，**不需要真的 import 本模块**。因此本模块的目标
只是让 `from typing import ...` 能编译通过，并提供少数值级 API。

本次补齐：缺失的常用名字（Annotated/Self/LiteralString/TypeGuard/TypeIs/
AbstractSet/MutableSet/ContextManager/AsyncContextManager/MappingView/
ByteString/TypeAliasType 等）、TypeVar 接受 CPython 的约束/关键字参数、
ParamSpec/TypeVarTuple 可调用、NewType 返回恒等函数（对 str 等任意基础
类型也正确透传）、dataclass_transform/deprecated 装饰器、get_overloads/
clear_overloads、no_type_check_decorator；assert_never 改为按 CPython 抛
AssertionError。

语义边界（不做「静默算错」的假装支持）：
- 只用于注解：`Generic[T]` 泛型基类、`TypeVar` 约束、`NamedTuple`、
  `TypedDict`、`Protocol` 的结构校验都不参与检查；
- `cast()` 是恒等透传；`TYPE_CHECKING` 恒为 False；
- 值级下标的返回值无意义，仅用于 `cast(List[int], xs)` 这类表达式能编译；
- `get_type_hints` 返回 {}，`get_args` 返回 []，`get_origin` 返回 0（运行期
  不保留类型表达式对象）；`NewType` 返回恒等函数而不是 CPython 的
  NewType 实例；`deprecated`/`dataclass_transform` 只做恒等透传，不发警告；
- `ParamSpec`/`TypeVarTuple` 返回占位 0（同 TypeVar）；`reveal_type`
  直接打印实参。
"""


class _SpecialForm:
    """占位类型表达式：值级下标 `Form[...]` 一律返回 0。"""

    def __getitem__(self, item: Any) -> int:
        return 0


# 注解解析器按名字特判的名字。值级下标（cast(List[int], xs)）需要可下标
# 对象，所以给实例；下标结果无意义，只保证表达式能编译。
List = _SpecialForm()
Dict = _SpecialForm()
Set = _SpecialForm()
FrozenSet = _SpecialForm()
Tuple = _SpecialForm()
Optional = _SpecialForm()
Union = _SpecialForm()
Iterable = _SpecialForm()
Iterator = _SpecialForm()
Sequence = _SpecialForm()
MutableSequence = _SpecialForm()
Mapping = _SpecialForm()
MutableMapping = _SpecialForm()
Collection = _SpecialForm()
Container = _SpecialForm()
Reversible = _SpecialForm()
Callable = _SpecialForm()
Type = _SpecialForm()
Generator = _SpecialForm()
AsyncGenerator = _SpecialForm()
AsyncIterable = _SpecialForm()
AsyncIterator = _SpecialForm()
Awaitable = _SpecialForm()
Coroutine = _SpecialForm()
Deque = _SpecialForm()
Counter = _SpecialForm()
DefaultDict = _SpecialForm()
OrderedDict = _SpecialForm()
ChainMap = _SpecialForm()
KeysView = _SpecialForm()
ItemsView = _SpecialForm()
ValuesView = _SpecialForm()
Pattern = _SpecialForm()
Match = _SpecialForm()
IO = _SpecialForm()
TextIO = _SpecialForm()
BinaryIO = _SpecialForm()
Text = _SpecialForm()
Any = _SpecialForm()
Annotated = 0
AbstractSet = 0
MutableSet = 0
ContextManager = 0
AsyncContextManager = 0
MappingView = 0
ByteString = 0


# 注解里通常**裸写**的名字（x: Final = 1）。注解解析器对它们没有特判，
# 会按作用域里的符号类型走：绑定成类/实例就会变成严格类型检查，绑定成
# 普通 int 值则退化成 unknown（宽松）。所以统一用 int 占位。
Final = 0
ClassVar = 0
Literal = 0
TypeAlias = 0
NoReturn = 0
Never = 0
Required = 0
NotRequired = 0
Unpack = 0
AnyStr = 0
Hashable = 0
Sized = 0
SupportsInt = 0
Concatenate = 0
NamedTuple = 0
TypedDict = 0
Protocol = 0
Generic = 0
Self = 0
LiteralString = 0
TypeGuard = 0
TypeIs = 0

TYPE_CHECKING = False


def cast(ty: Any, v: Any) -> Any:
    """恒等透传；类型只用于静态检查。"""
    return v


def TypeVar(name: str, *args: Any, bound: Any = None, covariant: bool = False,
            contravariant: bool = False, infer_variance: bool = False,
            default: Any = None) -> Any:
    """类型变量占位：返回 0（约束/协变等关键字参数接受但忽略）。"""
    return 0


def ParamSpec(name: str, *args: Any, bound: Any = None, covariant: bool = False,
              contravariant: bool = False, infer_variance: bool = False,
              default: Any = None) -> Any:
    """ParamSpec 占位：返回 0。"""
    return 0


def TypeVarTuple(name: str, *args: Any, default: Any = None) -> Any:
    """TypeVarTuple 占位：返回 0。"""
    return 0


def _identity(x: Any) -> Any:
    return x


def NewType(name: str, tp: Any) -> Any:
    """返回恒等可调用对象（对 int/str 等任意基础类型都透传实参）。"""
    return _identity


class _TypeAlias:
    name: str
    value: Any

    def __init__(self, name: str, value: Any) -> None:
        self.name = name
        self.value = value


def TypeAliasType(name: str, value: Any) -> Any:
    """返回占位别名对象（CPython 的 TypeAliasType 运行期对象不可求值）。"""
    return _TypeAlias(name, value)


def overload(f: Any) -> Any:
    # CPython 返回一个 _overload_dummy 函数；PA 的 @overload 由编译器在
    # 类型检查阶段消费并剥离，这里恒等返回即可（不建模运行期 dummy）。
    return f


def final(f: Any) -> Any:
    return f


def override(f: Any) -> Any:
    return f


def runtime_checkable(f: Any) -> Any:
    return f


def no_type_check(f: Any) -> Any:
    return f


def no_type_check_decorator(decorator: Any) -> Any:
    return decorator


def dataclass_transform(*args: Any, eq_default: bool = True,
                        order_default: bool = False,
                        kw_only_default: bool = False,
                        frozen_default: bool = False,
                        field_specifiers: Any = None) -> Any:
    """@dataclass_transform() / @dataclass_transform 占位：恒等装饰器。"""
    if len(args) > 0:
        return args[0]

    def _decorator(obj: Any) -> Any:
        return obj

    return _decorator


def deprecated(message: str, category: Any = None, stacklevel: int = 1) -> Any:
    """@deprecated(...) 占位：返回恒等装饰器（不发警告）。"""

    def _decorator(obj: Any) -> Any:
        return obj

    return _decorator


def get_overloads(func: Any) -> list:
    return []


def clear_overloads() -> None:
    pass


def get_type_hints(obj: Any) -> dict:
    return {}


def get_args(t: Any) -> list:
    return []


def get_origin(t: Any) -> int:
    return 0


def assert_type(v: Any, t: Any) -> Any:
    return v


def assert_never(x: Any) -> int:
    raise AssertionError("Expected code to be unreachable, but got: " + repr(x))


def reveal_type(x: Any) -> None:
    print(x)
