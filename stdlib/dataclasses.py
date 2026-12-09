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
"""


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
