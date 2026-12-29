class Base:
    def __init__(self, v: int) -> None:
        self.v = v

    def who(self) -> str:
        return "base:" + str(self.v)


class Child(Base):
    def __init__(self, v: int) -> None:
        super().__init__(v)
        self.extra = v * 2

    def who(self) -> str:
        return "child:" + str(self.v) + ":" + str(self.extra)


class Fancy:
    def __init__(self, v: int) -> None:
        self.v = v

    def __str__(self) -> str:
        return "F" + str(self.v)

    def __repr__(self) -> str:
        return "<Fancy " + str(self.v) + ">"

    def __bool__(self) -> bool:
        return self.v != 0


class Sized:
    def __init__(self, n: int) -> None:
        self.n = n

    def __len__(self) -> int:
        return self.n


def main() -> None:
    b = Base(3)
    c = Child(4)
    print(b.who(), c.who())
    print(isinstance(b, Base), isinstance(c, Base), isinstance(b, Child))
    print(Base.__name__, Child.__name__, type(b).__name__)
    f0 = Fancy(0)
    f5 = Fancy(5)
    print(str(f0), repr(f5), bool(f0), bool(f5))
    print(len(Sized(3)), bool(Sized(0)), bool(Sized(2)))
    f5.tag = "x"
    print(f5.tag, hasattr(f5, "tag"), hasattr(f5, "nope"))
    try:
        raise ValueError("bad")
    except ValueError as e:
        print(isinstance(e, ValueError), isinstance(e, Exception),
              isinstance(e, KeyError))
    z = 1 + 2j
    print(isinstance(z, complex), z == 1 + 2j, z == 2 + 1j)
    x: object = "abc"
    print(x == "abc", x == 123)
    print(len([1, 2, 3]), len({"a": 1}), 2 in [1, 2], "a" in {"a": 1})
    print(list(range(3)))


main()
