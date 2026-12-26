# Imported base module: calls to Shape.area inside this module are VCall -- even with
# no local subclass, they must NOT devirtualize on a unique slot implementation:
# importers may subclass Shape and override area() in another module, invisible to this vtable.
# (lower's sealed_classes_ likewise applies only to the entry module, for the same reason.)
class Shape:
    def __init__(self, n: int) -> None:
        self.n = n

    def area(self) -> int:
        return self.n


def area_of(s: Shape) -> int:
    return s.area()
