# Exception values and dunder returns: rich exceptions, multiple args, class-value exceptions
# Sections: dunder return, rich exceptions, multi-arg exceptions
# Each section is wrapped in its own function to avoid name/class conflicts across sections.

# -- dunder return --
def _case_1() -> None:
    # dunder return types are checked after body inference: unannotated methods pass if inferred
    # str/int/bool, unknown also allowed. getattr's third argument
    # is the result when the field is not in the static layout.
    class Point:
        def __init__(self, x: int, y: int) -> None:
            self.x = x
            self.y = y

        def __repr__(self):
            return "<" + str(self.x) + "," + str(self.y) + ">"

        def __len__(self):
            return 2

        def __bool__(self):
            return self.x != 0


    p = Point(1, 2)
    print(repr(p))
    print(len(p))
    print(bool(p), bool(Point(0, 0)))
    print(getattr(p, "x", 0))
    print(getattr(p, "z", -1))
    print(hasattr(p, "y"), hasattr(p, "z"))

# -- rich exceptions --
def _case_2() -> None:
    # Rich exception class (custom exception with fields/methods) as a normal class: fields, __init__, methods,
    # raise + except as e returns the real instance. e.code / e.describe() use normal class access.
    class MyError(ValueError):
        def __init__(self, code: int, name: str) -> None:
            super().__init__(name)
            self.code = code
            self.name = name

        def describe(self) -> str:
            return str(self.code) + ":" + self.name

        def dup(self) -> int:
            return self.code * 2


    def f(x: int) -> int:
        if x < 0:
            raise MyError(x, "negative")
        return x


    try:
        f(-3)
    except MyError as e:
        print(e.code)
        print(e.name)
        print(e.describe())
        print(e.dup())


    class Empty(ValueError):
        pass


    try:
        raise Empty("args-ok")
    except Empty as e:
        print(len(e.args), e.args)

# -- multi-arg exceptions --
def _case_3() -> None:
    # Builtin exception multi-arg construction: args tuple restored, raise->except matches CPython.
    e = ValueError('x', 'y', 'z')
    print(len(e.args), e.args[0], e.args[1], e.args[2])

    s = ValueError('only')
    print(len(s.args), s.args[0])

    def f():
        try:
            raise ValueError(10, 'msg', 'path')
        except ValueError as err:
            print('caught', len(err.args), err.args[0], err.args[1], err.args[2])
    f()

    try:
        raise RuntimeError('a', 'b')
    except RuntimeError as r:
        print('rt', len(r.args), r.args[0])

_case_1()
_case_2()
_case_3()

# --- expect ---
# <1,2>
# 2
# True False
# 1
# -1
# True False
# -3
# negative
# -3:negative
# -6
# 1 ('args-ok',)
# 3 x y z
# 1 only
# caught 3 10 msg path
# rt 2 a
