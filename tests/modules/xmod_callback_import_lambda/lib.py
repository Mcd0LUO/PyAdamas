def apply_i(f: Callable[[int], int], n: int) -> int:
    acc = 0
    for i in range(n):
        acc += f(i)
    return acc

def map_f(f: func(float) -> float, xs: list[float]) -> None:
    for i in range(len(xs)):
        xs[i] = f(xs[i])

class Box:
    def run(self, f: Callable[[int], int], n: int) -> int:
        acc = 0
        for i in range(n):
            acc += f(i)
        return acc
