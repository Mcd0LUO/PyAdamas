"""functools 的 stdlib 扩展层（原生模块 + Python 补丁）。

PyAdamas 的 functools 原生实现（typecheck/builtin_sigs.cpp 签名 + 降级里的特化）提供
reduce / wraps / partial / lru_cache；本文件只补原生没有的 CPython 接口。
导入时编译器把扩展源编成模块，接口与原生接口合并：原生名字优先，本文件里
原生没有的名字作为扩展全局导出（见 src/driver/build.cpp 的 kModuleTable）。
往 functools 补 API 只需要改这个文件，不用碰 src/。

语义边界（PyAdamas 不建模运行期函数元数据与缓存）：
- WRAPPER_ASSIGNMENTS / WRAPPER_UPDATES：与 CPython **3.14** 相同的常量。
  0.951 修：原值是 5 元组（含 `__annotations__`、缺 `__type_params__`），而
  3.14 的实际值是 6 项 —— PEP 649 把 `__annotations__` 换成了 `__annotate__`，
  另外多了 PEP 695 的 `__type_params__`。测试 175_functools_ext.py 当时把
  「5」固化成了 expect，等于把缺口写成了契约（已一并改正）。
- update_wrapper：返回 wrapper 本身；PyAdamas 里函数的 __name__/__doc__
  不可见（同原生 wraps 的「装饰器整层跳过」），这是等价语义。
- cache：等价恒等装饰器。返回值语义与 CPython 一致，但不缓存结果；需要真
  缓存请用原生 lru_cache(maxsize=None)。（扩展层里拿不到原生 lru_cache 的
  函数值，且包装器无法向 unknown 函数转发关键字参数，故不改成半吊子缓存。）
- cmp_to_key：返回一个可作 sorted(key=...) 的 key 函数。

  CPython 返回可比较的 K 实例，靠 __lt__ 调 cmp(a,b)。PyAdamas 的 sorted
  对类实例 key 会走 __lt__ 槽（按运行期键族分派），所以这里也返回
  _Key 实例：每个 cmp_to_key 调用把 cmp 追加到模块级 _cmp_fns 表并拿一个
  编号，_Key 保存 (val, fid)，比较时查表调用 cmp。这样：
  1. 支持多个 cmp_to_key key 同时存在/交叉使用（各自独立 fid）；
  2. 每次 sorted 只做 O(N log N) 次 cmp 调用，key 阶段 O(N)；
  3. _Key 是普通类实例，直接比较 `key(a) < key(b)` 也按 cmp 结果工作
     （支持 < <= > >= == !=）。
  边界：key 值是 _Key 实例而非 CPython 的 K；比较不同 fid 的 key 会按
  左操作数的 cmp 比较（CPython 的 K 同样按左操作数的 cmp）。cmp 返回值
  按 int 比较（`< 0`）。
"""

from typing import Callable

# CPython 3.14 实测：
#   ('__module__', '__name__', '__qualname__', '__doc__', '__annotate__', '__type_params__')
WRAPPER_ASSIGNMENTS = ("__module__", "__name__", "__qualname__", "__doc__",
                       "__annotate__", "__type_params__")
WRAPPER_UPDATES = ("__dict__",)


def update_wrapper(wrapper: Any, wrapped: Any) -> Any:
    return wrapper


def cache(func: Any) -> Any:
    return func


_cmp_fns: list = []


class _Key:
    val: object
    fid: int

    def __init__(self, val: object, fid: int) -> None:
        self.val = val
        self.fid = fid

    def _cmp(self, other: "_Key") -> int:
        fn = _cmp_fns[self.fid]
        return fn(self.val, other.val)

    def __lt__(self, other: "_Key") -> bool:
        return self._cmp(other) < 0

    def __le__(self, other: "_Key") -> bool:
        return self._cmp(other) <= 0

    def __gt__(self, other: "_Key") -> bool:
        return self._cmp(other) > 0

    def __ge__(self, other: "_Key") -> bool:
        return self._cmp(other) >= 0

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, _Key):
            return False
        return self._cmp(other) == 0

    def __ne__(self, other: Any) -> bool:
        if not isinstance(other, _Key):
            return True
        return self._cmp(other) != 0


def cmp_to_key(cmp: Any) -> Callable[[Any], _Key]:
    """把比较函数 cmp(a,b)->int 转成可用于 sorted(key=...) 的 key 函数。

    结果与 CPython functools.cmp_to_key 一致：`sorted(xs, key=cmp_to_key(cmp))`
    等价于按 cmp 定义的次序排列 xs。详见模块 docstring 的语义边界。
    """
    _cmp_fns.append(cmp)
    fid = len(_cmp_fns) - 1

    def key(v: object) -> _Key:
        return _Key(v, fid)

    return key
