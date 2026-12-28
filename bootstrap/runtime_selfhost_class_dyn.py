class Base:
    def __init__(self, x: int) -> None:
        self.x = x

    def val(self) -> int:
        return self.x + 1

    def speak(self) -> str:
        return "base"


class Child(Base):
    def __init__(self, x: int) -> None:
        super().__init__(x)

    def val(self) -> int:
        return super().val() * 2

    def speak(self) -> str:
        return "child"


class Other:
    def speak(self) -> str:
        return "other"


def call_speak(o: object) -> str:
    return o.speak()


def as_int_list(x: object) -> list[int]:
    return x


def as_int_dict(x: object) -> dict[int, int]:
    return x


def main() -> None:
    c = Child(10)
    b = Base(4)
    print(c.val())
    print(b.val())
    print(isinstance(c, Base))
    print(isinstance(c, Child))
    print(isinstance(b, Child))
    print(Child.__name__)
    print(Base.__name__)
    print(type(c).__name__)
    print(call_speak(c))
    print(call_speak(b))
    print(call_speak(Other()))
    raw_list: list[object] = [0, 1, 42, 65535]
    ints: list[int] = as_int_list(raw_list)
    print(len(ints), ints[0], ints[3])
    raw_dict: dict[object, object] = {1: 10, 2: 20, 3: 30}
    idict: dict[int, int] = as_int_dict(raw_dict)
    print(len(idict), idict[1], idict[3])


main()
