# Guarded list fold: real fast-path hits, mixed slow targets, empty list,
# last binding, old-binding destructor and exception fallback.

log: list[int] = []


class Shape:
    def area(self) -> int:
        return 0


class Rect(Shape):
    def __init__(self, w: int, h: int) -> None:
        self.w = w
        self.h = h
    def area(self) -> int:
        return self.w * self.h


class Square(Rect):
    def __init__(self, s: int) -> None:
        self.w = s
        self.h = s


class SideEffect(Shape):
    def __init__(self, n: int) -> None:
        self.n = n
    def area(self) -> int:
        log.append(self.n)
        return self.n


class Throwing(Shape):
    def area(self) -> int:
        raise ValueError("boom")


class Tracked(Shape):
    def __init__(self, n: int) -> None:
        self.n = n
    def area(self) -> int:
        return self.n
    def __del__(self) -> None:
        print("del", self.n)


def check_positive() -> None:
    positive: list[Shape] = [Rect(2, 3), Square(4), Shape()]
    s: Shape = positive[0]
    pos_total: int = 0
    for r in range(3):
        for s in positive:
            pos_total += s.area()
    print("positive", pos_total)


def check_mixed() -> None:
    mixed: list[Shape] = [Rect(2, 3), Square(4), SideEffect(5), Rect(1, 1)]
    s: Shape = mixed[0]
    mixed_total: int = 0
    for r in range(2):
        for s in mixed:
            mixed_total += s.area()
    print("mixed", mixed_total, log[0], log[1])
    print("last", s.area())


def check_empty() -> None:
    empty: list[Shape] = []
    empty_total: int = 0
    for r in range(3):
        for s in empty:
            empty_total += s.area()
    print("empty", empty_total)


def check_destructor() -> None:
    s: Shape = Tracked(9)
    leaf: list[Shape] = [Rect(2, 2)]
    leaf_total: int = 0
    for r in range(2):
        for s in leaf:
            leaf_total += s.area()
    print("destructor", leaf_total)


def check_raising() -> None:
    raising: list[Shape] = [Rect(2, 2), Throwing()]
    s: Shape = raising[0]
    raising_total: int = 0
    try:
        for r in range(2):
            for s in raising:
                raising_total += s.area()
    except ValueError as e:
        print("caught", raising_total, str(e))


check_positive()
check_mixed()
check_empty()
check_destructor()
check_raising()

# --- expect ---
# positive 66
# mixed 56 5 5
# last 1
# empty 0
# del 9
# destructor 8
# caught 4 boom
