# P5 收尾（dynattr）：跨模块的内建 getattr()/hasattr() 完整解析。
# 定义模块的类带 __getattr__ + 动态 dict 槽；定义模块自己的 lookup()/has()
# 用非字面量 getattr/hasattr（静态字段 / dict / __getattr__ / 缺省），导入方
# 对导入类实例做同样的操作，确保跨模块的字段表/dunder 槽解析一致。
class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base
        setattr(self, "tag", 10)

    def __getattr__(self, name: str) -> int:
        return 42


class Plain:
    def __init__(self, v: int) -> None:
        self.x: int = v


def make(v: int) -> Proxy:
    return Proxy(v)


def make_plain(v: int) -> Plain:
    return Plain(v)


def lookup(p: Proxy, name: str, dflt: int) -> int:
    return getattr(p, name, dflt)


def lookup_plain(p: Plain, name: str, dflt: int) -> int:
    return getattr(p, name, dflt)


def has(p: Proxy, name: str) -> bool:
    return hasattr(p, name)


def has_plain(p: Plain, name: str) -> bool:
    return hasattr(p, name)
