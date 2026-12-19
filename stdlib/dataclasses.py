"""dataclasses —— @dataclass 装饰器（P4 块4，PYADAMAS_LANG_GAPS）。

pa 的 @dataclass 是**编译期展开**：类型检查阶段按字段注解合成
__init__/__repr__/__eq__ 注入类体（src/typecheck/dataclass.cpp），运行期
这个装饰器只是恒等函数（门控开时降级器甚至跳过调用）。门控关时导入可用、
装饰器恒等，但带参构造不合成 __init__（与基线 @dataclass 口径一致）。

v2 范围（docs/lang-gaps-landing.md §8 块4）：单类 + 字面量默认值 +
`field(default=...)` / `field(default_factory=list|dict|set|str|bytes|零参函数)`
+ int/float/bool/str/bytes/list/dict/tuple/set 字段。继承 dataclass /
frozen / order / kw_only / slots / unsafe_hash / ClassVar / InitVar → 门控
开时编译期明确报错。field() 只在门控关或非法形态下走运行期兜底。

运行期只补了少量同形名字：FrozenInstanceError、MISSING、KW_ONLY、Field、
InitVar；fields / is_dataclass / astuple / replace / make_dataclass 需要
类上的运行期字段表/标记（编译器展开目前不发射），这里给出明确的
NotImplementedError 占位，不做静默错值。
"""


class FrozenInstanceError(AttributeError):
    """frozen dataclass 写字段时 CPython 抛的异常（pa 不强制 frozen）。"""


# 哨兵用唯一字符串字面量：pa 的模块常量表只导出字面量/元组/dict，
# 类实例哨兵无法通过 from-import / 模块属性读取（会 fail-closed）。
MISSING = "__pyadamas_dataclasses_MISSING__"
KW_ONLY = "__pyadamas_dataclasses_KW_ONLY__"


class Field:
    """占位字段描述符；合法形态由编译期展开消费，运行期不构造。"""

    name: str
    type: Any
    default: Any
    default_factory: Any

    def __init__(self) -> None:
        self.name = ""
        self.type = None
        self.default = MISSING
        self.default_factory = MISSING


class InitVar:
    """占位 InitVar 标记（v2 在编译期明确拒绝 InitVar 字段）。"""

    pass


def dataclass(cls: unknown = None, **kwargs: object) -> unknown:
    """恒等装饰器：真实展开在编译期完成。

    0.484：签名要接受 CPython 的那套关键字参数（frozen/order/kw_only/...），
    否则 check 一加载模块接口就会先报 "unexpected keyword argument 'frozen'"，
    把 lang-gaps 展开路径里更准确的 "decorator option 'frozen' is not supported"
    盖掉（tests/fail/352..354）。选项的合法性由 typecheck/dataclass.cpp 判。
    """
    return cls


def field(*args, **kwargs) -> unknown:
    """field() 描述符：合法形态在编译期展开（default/default_factory）。

    门控开时类体初值由 typecheck/dataclass.cpp 改写，运行期不会走到这里；
    本函数只是门控关或非法形态的兜底（非法形态在展开期已明确报错）。
    """
    raise NotImplementedError("dataclasses.field() is only supported inside a dataclass lang-gaps v2 expansion")


def asdict(obj: unknown) -> dict[str, unknown]:
    """asdict(instance)：@dataclass 实例的字段字典（R20）。

    与 @dataclass 一样是**编译期展开**：降级层按实参静态类型的字段表生成
    dict 构造（复用 vars() 的同一条路径），运行期不走到这里。因此实参必须
    有静态已知的 @dataclass 类型；字段值直接搬运（v1 不做 CPython 的深拷贝 /
    嵌套 dataclass 递归），字段值类型为标量或容器时与 CPython 输出一致。
    """
    raise NotImplementedError("dataclasses.asdict() is a compile-time expansion; the argument must have a statically known @dataclass type")


def astuple(obj: unknown) -> tuple:
    """astuple(instance)：需要运行期字段表，编译器尚未发射字段标记。"""
    raise NotImplementedError("dataclasses.astuple() requires runtime dataclass field metadata not emitted by the compiler")


def fields(class_or_instance: unknown) -> tuple:
    """fields(cls_or_obj)：需要运行期字段表，编译器尚未发射字段标记。"""
    raise NotImplementedError("dataclasses.fields() requires runtime dataclass field metadata not emitted by the compiler")


def is_dataclass(obj: unknown) -> bool:
    """is_dataclass(obj)：编译器展开不发射运行期标记，无法可靠判断。"""
    raise NotImplementedError("dataclasses.is_dataclass() requires a runtime dataclass marker not emitted by the compiler")


def replace(obj: unknown, **changes: object) -> unknown:
    """replace(instance, **changes)：需要运行期字段表与动态关键字构造。"""
    raise NotImplementedError("dataclasses.replace() requires runtime dataclass field metadata not emitted by the compiler")


def make_dataclass(cls_name: str, fields: Any, **kwargs: object) -> unknown:
    """make_dataclass(...)：需要运行期动态类构造，pa 类布局是编译期的。"""
    raise NotImplementedError("dataclasses.make_dataclass() requires runtime class creation, which pyadamas does not model")
