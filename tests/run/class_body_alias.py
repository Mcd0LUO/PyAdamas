# Method aliases in class bodies (legal in CPython, very common in the stdlib):
#   _weakrefset.py's __sub__ = difference, doctest.py's __str__ = shortDescription,
#   multiprocessing/process.py's pid = ident (property alias).
# CPython class bodies evaluate in order and def binds the name on the spot; pyadamas methods are not first-class values,
# so aliases become 'two method slots sharing an implementation' at compile time; dunder dispatch and normal calls use the same copy.


class A:
    def short(self) -> str:
        return "x"

    __str__ = short          # dunder alias: str(a) / print(a) / a.__str__()
    alias = short            # Normal method alias


class S:
    def __init__(self, n: int) -> None:
        self.n: int = n

    def difference(self, other: S) -> int:
        return self.n - other.n

    def _len(self) -> int:
        return self.n

    __sub__ = difference     # Operator dunder aliases
    __len__ = _len


class P:
    def __init__(self) -> None:
        self._pid: int = 42

    @property
    def ident(self) -> int:
        return self._pid

    pid = ident              # Property alias: reading p.pid goes through the same getter


class C:
    def __init__(self) -> None:
        self.v: int = 7

    @classmethod
    def make(cls) -> "C":
        return C()

    @staticmethod
    def helper(a: int) -> int:
        return a + 1

    create = make            # classmethod alias
    util = helper            # staticmethod alias


a: A = A()
print(a.__str__())
print(str(a))
print(a)
print(a.alias())

s1: S = S(9)
s2: S = S(4)
print(s1 - s2)
print(len(s1))

p: P = P()
print(p.pid)
print(p.ident)

c: C = C.create()
print(c.v)
print(C.util(41))

# --- expect ---
# x
# x
# x
# x
# 5
# 9
# 42
# 42
# 7
# 42
