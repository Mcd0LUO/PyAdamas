class Greeter:
    def __init__(self, name: str) -> None:
        self.name = name

    def hello(self, who: str) -> str:
        return "hi " + who + " from " + self.name


class Dyn:
    def __init__(self) -> None:
        self.base = 10

    def __getattr__(self, name: str) -> str:
        return "dyn:" + name


class Prop:
    def __init__(self, v: int) -> None:
        self._v = v

    @property
    def v(self) -> int:
        return self._v

    @v.setter
    def v(self, x: int) -> None:
        self._v = x * 2


class Idx:
    def __getitem__(self, i: int) -> int:
        return i * 3

    def __float__(self) -> float:
        return 1.5


def main() -> None:
    g: object = Greeter("bob")
    print(g.name)
    g.name = "alice"
    print(g.name)
    print(g.hello("carol"))
    print(getattr(g, "name"), hasattr(g, "name"), hasattr(g, "missing"))
    print(getattr(g, "missing", "dflt"))
    d: object = Dyn()
    print(d.base, d.foo)
    p: object = Prop(3)
    print(p.v)
    p.v = 5
    print(p.v)
    ix: object = Idx()
    print(ix[4], float(ix))


main()
