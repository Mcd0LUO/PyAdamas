
from functools import partial
def plus(a: int, b: int) -> int:
    return a + b
class Mul:
    def twice(self, x: int) -> int:
        return x * 2
p = partial(plus, 5)
m = Mul()
q = m.twice
r = partial(plus, 7)
print(p(1), q(4), r(3))

# --- expect ---
# 6 8 10
