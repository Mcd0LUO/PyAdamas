# Cross-module base class: Derived imports it and calls its methods via super().
class Shape:
    def __init__(self, name: str) -> None:
        self.name = name
        self.area = 0.0

    def describe(self) -> str:
        return self.name + " area=" + str(self.area)
