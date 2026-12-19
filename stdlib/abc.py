"""abc 模块的 pyadamas 子集（纯 pyadamas 源码，随编译器分发）。

`class Shape(ABC)` + `@abstractmethod` 声明式用法可用，而且是**真的**：
- `@abstractmethod` 标记方法（编译期事实，运行期装饰器仍是恒等函数）；
- 含未实现抽象方法的类**不能实例化**：编译期报
  "cannot instantiate abstract class 'A' (abstract method 'f' is not implemented)"；
- 子类实现了全部抽象方法后即可实例化（抽象方法可被普通方法覆盖）。

运行期补充了 get_cache_token（恒 0）与 update_abstractmethods（恒等返回类）
以便 import 兼容；abstractclassmethod/abstractstaticmethod 仍是恒等装饰器。

限制：`ABCMeta` 不能当 metaclass 用（metaclass= 仍未建模）；
`__isabstractmethod__` 运行期属性、`abc.register()` 虚拟子类、真实
`abstractproperty` 描述符不支持。
"""


class ABC:
    pass


class ABCMeta:
    pass


def abstractmethod(f: Any) -> Any:
    """抽象方法标记：编译期由 typecheck 识别并记录，运行期原样返回函数。"""
    return f


def abstractclassmethod(f: Any) -> Any:
    return f


def abstractstaticmethod(f: Any) -> Any:
    return f


def get_cache_token() -> int:
    """虚拟子类缓存令牌占位：pa 不做 abc.register，恒返回 0。"""
    return 0


def update_abstractmethods(cls: Any) -> Any:
    """占位：抽象方法集合在编译期已确定，运行期原样返回类。"""
    return cls
