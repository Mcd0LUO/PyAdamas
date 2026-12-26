
from typing import Callable
def factory(n: int):
    def calc(x: int = 4) -> int:
        return x + n
    return calc
def run(cb: Callable[[int], int]) -> int:
    return cb()
print(run(factory(9)))

# --- expect ---
# 13
