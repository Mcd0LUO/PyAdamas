# Class field function values (cb: Callable[...] / func(...) -> R): assignment inference and calls.
class C:
    cb: Callable[[int], int]
    def __init__(self) -> None:
        self.cb = lambda x: x + 1
    def run(self, n: int) -> int:
        return self.cb(n)

class D:
    fs: list[func(int) -> int]
    def __init__(self) -> None:
        self.fs = [lambda x: x + 2, lambda x: x * 3]
    def sum_all(self, n: int) -> int:
        acc = 0
        for f in self.fs:
            acc += f(n)
        return acc

c = C()
d = D()
print(c.run(4))
print(d.sum_all(5))

# --- expect ---
# 5
# 22
