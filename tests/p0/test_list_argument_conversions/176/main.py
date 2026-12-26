import other
def first(xs: list[float]) -> float:
    return xs[0]
class Reader:
    def first(self, xs: list[float]) -> float:
        return xs[0]
callbacks = [first]
xs: list[object] = [2.5]
print(other.Reader().first(xs))
