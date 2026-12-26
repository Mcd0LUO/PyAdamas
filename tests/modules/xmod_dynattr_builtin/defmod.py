# P5 (dynattr wrap-up): full resolution of builtin getattr()/hasattr() across modules.
# The defining class has __getattr__ and a dynamic dict slot; its lookup()/has() use
# non-literal getattr/hasattr (static field / dict / __getattr__ / default); the importer
# does the same on instances, ensuring field-table/dunder-slot resolution matches.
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
