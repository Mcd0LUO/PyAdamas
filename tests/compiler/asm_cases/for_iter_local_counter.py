# user-class iteration with a function-local loop variable (local target inside handler region)
class R:
    def __init__(self) -> None:
        self.i: int = 0

    def __iter__(self):
        return self

    def __next__(self) -> int:
        self.i = self.i + 1
        if self.i > 3:
            raise StopIteration()
        return self.i


def run() -> int:
    n: int = 0
    for v in R():
        n = n + 1
    return n


print(run())
