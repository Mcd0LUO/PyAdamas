# expect: unsupported: unknown name short
# Class bodies evaluate in order: an alias only sees defs executed earlier.
class A:
    __str__ = short

    def short(self) -> str:
        return "x"
