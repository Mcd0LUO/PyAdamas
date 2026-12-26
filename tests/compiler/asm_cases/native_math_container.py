# math container functions (list[float]/list[int] arguments).
import math

xs: list[float] = [0.1, 0.2, 0.3]
ys: list[float] = [3.0, 4.0]
print(math.fsum(xs))
print(math.prod([2, 3, 4]))
print(math.sumprod([1, 2], [3, 4]))
print(math.dist([0.0, 0.0], ys))
