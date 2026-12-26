def change(xs: list[object]) -> None:
    xs.append(3.0)
    xs[0] = 2.5
class Writer:
    def change(self, xs: list[object]) -> None:
        xs.append(3.0)
        xs[0] = 2.5
class Builder:
    def __init__(self, xs: list[object]) -> None:
        xs.append(3.0)
        xs[0] = 2.5
