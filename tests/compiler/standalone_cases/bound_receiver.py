from typing import Callable


class Scale:
    def __init__(self, by: float) -> None:
        self.by: float = by

    def apply(self, x: float) -> float:
        return self.by * x


def make_scale(k: float) -> Callable[[float], float]:
    return Scale(k).apply


double = make_scale(2.0)
half = make_scale(0.5)
print(double(1.25), half(9.0))
print(double(-4.5))


class Base:
    def score(self, x: int) -> int:
        return x + 2


class Child(Base):
    def score(self, x: int) -> int:
        return x + 10


def bind(obj: Base) -> Callable[[int], int]:
    return obj.score


ref = bind(Child())
print(ref(3))

# --- expect ---
# 2.5 4.5
# -9.0
# 13
