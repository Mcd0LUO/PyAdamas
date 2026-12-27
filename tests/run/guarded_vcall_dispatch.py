# Ordinary virtual calls: one set of call sites receives the base, an inherited implementation and different same-slot overrides.
from typing import Any


class Reading:
    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def tag(self) -> int:
        return 11

    def value(self) -> int:
        return self.x

    def product(self) -> int:
        return self.x * self.y


class SwappedReading(Reading):
    def tag(self) -> int:
        return 29

    def value(self) -> int:
        return self.y

    def product(self) -> int:
        return self.y * self.y


class InheritedReading(SwappedReading):
    pass


class CountingReading(Reading):
    def tag(self) -> int:
        return 47

    def value(self) -> int:
        self.x += 1
        return self.x


class BrokenReading(Reading):
    def tag(self) -> int:
        self.x += 1
        return 59

    def product(self) -> int:
        self.x += 10
        raise ValueError("broken product")


class UnrelatedReading:
    # Same slot as Reading's method, but not a subclass of it, and with a different field layout.
    def __init__(self, x: int, y: int) -> None:
        self.y = y
        self.x = x

    def tag(self) -> int:
        return 71

    def value(self) -> int:
        return self.x - self.y

    def product(self) -> int:
        return self.x * self.y + 5


def probe(reading: Reading) -> None:
    tag = reading.tag()
    # value's fallback must run exactly once, and the following product must see the new value.
    value = reading.value()
    product = reading.product()
    print(tag, value, product)


# Any lets non-subclasses sharing the slot pass a call site statically typed as Reading.
unrelated: Any = UnrelatedReading(8, 9)
counting = CountingReading(10, 7)
readings: list[Reading] = [
    Reading(3, 5),
    SwappedReading(4, 6),
    InheritedReading(6, 8),
    unrelated,
    counting,
    counting,
    BrokenReading(9, 2),
    Reading(-2, 4),
]
for reading in readings:
    try:
        probe(reading)
    except ValueError as err:
        # Writes before the throw must be preserved; a print in probe must not execute.
        print("caught", err, reading.x)

# --- expect ---
# 11 3 15
# 29 6 36
# 29 8 64
# 71 -1 77
# 47 11 77
# 47 12 84
# caught broken product 20
# 11 -2 -8
